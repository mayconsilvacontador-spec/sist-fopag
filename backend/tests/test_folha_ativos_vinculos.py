"""Folha de Ativos por tipo de vínculo (efetivo → RPPS, comissionado → INSS, estagiário → nada), coluna TIPO_VINCULO
da tabela padrão de servidores e planilha de variáveis do mês (dados FICTÍCIOS)."""
import io
from datetime import date
from decimal import Decimal

import openpyxl

from apps.cadastros.models import Ente, Organ, Position
from apps.employment.models import EmploymentLink, FunctionalEvent
from apps.folha.tax import inss_contribution
from apps.institutions.services import set_parameter
from apps.people.importers.sprev import SprevImporter
from apps.people.models import ImportBatch
from apps.pessoal.models import ActiveEntry, ActivePayslip

from .test_fase5 import cpf, folha, person  # noqa: F401

URL = "/api/v1/ativos"


def _cenario(inst):
    set_parameter(inst, "arrecadacao.aliquota_patronal", "0.24", date(2025, 9, 1))
    organ = Organ.objects.create(institution=inst, ente=Ente.objects.create(institution=inst, name="Município"),
                                 name="Prefeitura (fictícia)")
    links = {}
    for n, (reg, tipo, regime, salary) in enumerate([("5001", 1, "ESTATUTARIO", "4000.00"),
                                                      ("5002", 5, "CELETISTA", "3000.00"),
                                                      ("5003", 6, "CELETISTA", "1500.00")]):
        pos = Position.objects.create(institution=inst, name=f"CARGO FICTÍCIO {reg}")
        p = person(inst, 410000001 + n, f"Pessoa Fictícia {reg}", date(1990, 1, 1))
        links[reg] = EmploymentLink.objects.create(
            institution=inst, person=p, organ=organ, position=pos, registration=reg, link_type=tipo, regime=regime,
            public_service_start=date(2025, 3, 1), ente_start=date(2025, 3, 1), position_start=date(2025, 3, 1),
            base_salary=Decimal(salary), segment="PREVIDENCIARIO")
    return organ, links


def test_inss_progressivo():
    tabela = {"faixas": [["1621.00", "0.075"], ["2902.84", "0.09"], ["4354.27", "0.12"], ["8475.55", "0.14"]]}
    # 1.621×7,5% + 1.281,84×9% + 97,16×12% = 121,575 + 115,3656 + 11,6592
    assert inss_contribution(tabela, Decimal("3000.00")) == (Decimal("248.60"), Decimal("3000.00"))
    assert inss_contribution(tabela, Decimal("20000"))[1] == Decimal("8475.55")  # limitada ao teto


def test_contribuicao_pelo_tipo_de_vinculo(institution, master, client_for, folha):  # noqa: F811
    c = client_for(master)
    organ, links = _cenario(institution)
    run = c.post(f"{URL}/folhas/", {"orgao": str(organ.pk), "ano": 2026, "mes": 1}, format="json").json()
    r = c.post(f"{URL}/folhas/{run['id']}/calcular/")
    assert r.status_code == 200, r.json()
    t = r.json()["totals"]
    assert t["por_previdencia"] == {"RPPS": 1, "INSS": 1, "NENHUM": 1}
    assert Decimal(t["contribuicao_servidor"]) == Decimal("560.00")  # só o efetivo: 14% de 4.000
    assert Decimal(t["contribuicao_inss"]) == Decimal("248.60")
    assert t["por_massa"]["PREVIDENCIARIO"]["servidores"] == 1  # comissionado/estagiário fora das massas do RPPS

    def slip(reg):
        s = ActivePayslip.objects.get(run_id=run["id"], registration=reg)
        return s, {i.rubric.calc: i.amount for i in s.items.select_related("rubric")}

    efetivo, it = slip("5001")
    assert it["CONTRIB_RPPS"] == Decimal("560.00") and "CONTRIB_INSS" not in it
    assert efetivo.employer_contribution == Decimal("960.00") and efetivo.memory["previdencia"] == "RPPS"
    comiss, it = slip("5002")
    assert it["CONTRIB_INSS"] == Decimal("248.60") and "CONTRIB_RPPS" not in it
    assert comiss.rpps_base == 0 and comiss.employer_contribution == 0
    estag, it = slip("5003")
    assert set(it) == {"VENCIMENTO"} and estag.net == Decimal("1500.00") and estag.memory["previdencia"] == "NENHUM"

    # o relatório da folha separa efetivos (RPPS) de comissionados/estagiários
    d = c.get("/api/v1/folha/relatorio-folha/", {"ano": 2026, "mes": 1, "grupo": "ATIVOS"}).json()["demonstrativo"]
    assert d["efetivos"] == 1 and d["rgps"] == 2 and Decimal(d["contrib_rgps"]) == Decimal("248.60")


def test_importacao_com_tipo_de_vinculo(institution):
    base = {"NOME": "Servidor Fictício", "DATA_NASCIMENTO": "10/02/1990", "SEXO": "M", "ORGAO": "Prefeitura Fictícia",
            "CARGO": "ASSESSOR", "DATA_NOMEACAO": "01/02/2026"}
    rows = [dict(base, CPF=cpf(420000001), MATRICULA="1", TIPO_VINCULO="COMISSIONADO"),
            dict(base, CPF=cpf(420000002), MATRICULA="2", TIPO_VINCULO="6"),
            dict(base, CPF=cpf(420000003), MATRICULA="3", PREVIDENCIA_COMPLEMENTAR="S"),
            dict(base, CPF=cpf(420000004), MATRICULA="4", TIPO_VINCULO="TERCEIRIZADO")]
    b = ImportBatch.objects.create(institution=institution, source_system="teste")
    rep = SprevImporter(institution, b, "teste").run([("SERVIDORES_PADRAO.csv", rows)], apply=True)
    assert rep["total_erros"] == 1, rep["erros"]  # TIPO_VINCULO inválido
    got = {lk.registration: lk for lk in EmploymentLink.objects.filter(institution=institution)}
    assert (got["1"].link_type, got["1"].regime) == (5, "CELETISTA")
    assert (got["2"].link_type, got["2"].regime) == (6, "CELETISTA")
    assert (got["3"].link_type, got["3"].regime, got["3"].complementary_pension) == (1, "ESTATUTARIO", True)


def _xlsx(rows):
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "VARIAVEIS"
    ws.append(["MATRICULA", "CODIGO_RUBRICA", "VALOR", "PERCENTUAL", "DIAS", "ATE", "PARCELAS", "PROCESSO"])
    for r in rows:
        ws.append(r)
    buf = io.BytesIO()
    wb.save(buf)
    buf.seek(0)
    buf.name = "variaveis.xlsx"
    return buf


def test_planilha_de_variaveis_do_mes(institution, master, consulta, client_for, folha):  # noqa: F811
    c = client_for(master)
    organ, links = _cenario(institution)
    r = c.get(f"{URL}/lancamentos/modelo-variaveis/")
    assert r.status_code == 200
    wb = openpyxl.load_workbook(io.BytesIO(r.content))
    assert {"VARIAVEIS", "AJUDA", "RUBRICAS", "SERVIDORES"} <= set(wb.sheetnames)
    assert [x.value for x in wb["SERVIDORES"]["A"]][1:] == ["5001", "5002", "5003"]

    rows = [["5001", "1012", "350,00", "", "", "", "", "123/2026"],   # horas extras só de 01/2026
            ["5001", "1010", "", "10", "", "03/2026", "", "124/2026"],  # gratificação de 10% por 3 meses
            ["5002", "2012", "100,00", "", "", "", "5", ""],            # desconto em 5 parcelas
            ["5003", "2003", "", "", "2", "", "", ""]]                  # 2 faltas
    url = f"{URL}/lancamentos/importar-variaveis/"
    assert client_for(consulta).post(url, {"file": _xlsx(rows), "ano": 2026, "mes": 1}).status_code == 403
    conf = c.post(url, {"file": _xlsx(rows + [["9999", "1012", "1", "", "", "", "", ""],
                                              ["5001", "2001", "1", "", "", "", "", ""]]), "ano": 2026, "mes": 1})
    assert conf.status_code == 200, conf.json()
    assert [e["linha"] for e in conf.json()["erros"]] == [6, 7] and not conf.json()["gravado"]
    assert not ActiveEntry.objects.exists()  # conferência não grava
    r = c.post(url, {"file": _xlsx(rows), "ano": 2026, "mes": 1, "confirmar": "1"}).json()
    assert r["gravado"] and (r["lancamentos"], r["faltas"]) == (3, 1), r
    he = ActiveEntry.objects.get(link=links["5001"], rubric__code="1012")
    assert (he.start, he.end, he.reference) == (date(2026, 1, 1), date(2026, 1, 1), "123/2026")
    assert ActiveEntry.objects.get(rubric__code="1010").end == date(2026, 3, 1)
    parc = ActiveEntry.objects.get(rubric__code="2012")
    assert parc.installments == 5 and parc.end is None
    assert FunctionalEvent.objects.get(link=links["5003"], event_type="FALTAS").days == 2
    again = c.post(url, {"file": _xlsx(rows), "ano": 2026, "mes": 1, "confirmar": "1"}).json()
    assert again["ignoradas"] == 4 and ActiveEntry.objects.count() == 3  # repetir não duplica

    run = c.post(f"{URL}/folhas/", {"orgao": str(organ.pk), "ano": 2026, "mes": 1}, format="json").json()
    c.post(f"{URL}/folhas/{run['id']}/calcular/")
    items = {i.code: i.amount for i in ActivePayslip.objects.get(run_id=run["id"], registration="5001").items.all()}
    assert items["1012"] == Decimal("350.00") and items["1010"] == Decimal("400.00")
    estag = ActivePayslip.objects.get(run_id=run["id"], registration="5003")
    assert estag.net == Decimal("1400.00")  # 1.500 − 2 faltas (1.500/30×2)
