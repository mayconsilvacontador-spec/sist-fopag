"""Processo administrativo da folha e folha suplementar: tudo calculado pelo motor do sistema (dados FICTÍCIOS)."""
from datetime import date
from decimal import Decimal

from django.core.files.uploadedfile import SimpleUploadedFile

from apps.concessao.models import Benefit
from apps.folha import services as folha_services
from apps.folha.models import Difference, Entry, PayrollEntry, PayrollRun
from apps.pessoal.models import ActivePayslip
from apps.processofolha import demonstrativos
from apps.protocolo.models import Sector

from .conftest import PASSWORD
from .test_fase5 import folha, person  # noqa: F401
from .test_folha_ativos_vinculos import _cenario

URL = "/api/v1/folha/processos"
PDF = b"%PDF-1.4 comprovante ficticio"


def _sector(inst):
    return Sector.objects.get_or_create(institution=inst, code="FOL", defaults={"name": "Folha"})[0]


def _benefit(inst, group, n=1, amount="9000.00"):
    p = person(inst, 460000000 + n, f"Aposentada Fictícia {n}", date(1970, 3, 20), sex=1)
    return Benefit.objects.create(institution=inst, kind="APOSENTADORIA", modality=1, beneficiary=p, payroll_group=group,
                                  start_date=date(2020, 1, 1), amount=Decimal(amount), registration=f"A{n}")


def _open(c, inst, group, mes=1):
    r = c.post(f"{URL}/", {"categoria": "BENEFICIOS", "modalidade": "MENSAL", "ano": 2026, "mes": mes, "massa": str(group.pk),
                           "setor": str(_sector(inst).pk), "fundo": "Fundo Financeiro"}, format="json")
    assert r.status_code == 201, r.json()
    return r.json()["id"]


def _detail(c, pid):
    r = c.get(f"{URL}/{pid}/")
    assert r.status_code == 200, r.json()
    return r.json()


def _check_all(c, pid):
    for item in _detail(c, pid)["checklist"]:
        assert c.post(f"{URL}/{pid}/checklist/", {"chave": item["chave"], "marcado": True}, format="json").status_code == 200


def _close(c, pid, run_url):
    """Calcular → checklist → conferir → aprovar → fechar, pelos endpoints de sempre da folha."""
    assert c.post(f"{run_url}/calculate/").status_code == 200
    _check_all(c, pid)
    assert c.post(f"{run_url}/check/").status_code == 200
    assert c.post(f"{URL}/{pid}/aprovar/", {"password": PASSWORD}, format="json").status_code == 200
    r = c.post(f"{run_url}/close/")
    assert r.status_code == 200, r.json()


def _record(c, pid, tipo, valor="100.00", name="doc.pdf"):
    r = c.post(f"{URL}/{pid}/registros/", {"tipo": tipo, "numero": "1/2026", "data": "2026-01-30", "valor": valor,
                                           "file": SimpleUploadedFile(name, PDF, content_type="application/pdf")}, format="multipart")
    assert r.status_code == 201, r.json()


def test_processo_completo_da_folha(institution, master, consulta, client_for, folha):  # noqa: F811
    c = client_for(master)
    _benefit(institution, folha)
    assert client_for(consulta).post(f"{URL}/", {}, format="json").status_code == 403
    pid = _open(c, institution, folha)
    d = _detail(c, pid)
    assert d["situacao"] == "ELABORACAO" and d["folha"]["kind"] == "MENSAL"
    run_url = f"/api/v1/folha/folhas/{d['folha']['id']}"
    # geração duplicada da mensal é recusada pelo motor
    dup = c.post(f"{URL}/", {"categoria": "BENEFICIOS", "modalidade": "MENSAL", "ano": 2026, "mes": 1, "massa": str(folha.pk),
                             "setor": str(_sector(institution).pk)}, format="json")
    assert dup.status_code == 409
    assert c.post(f"{run_url}/calculate/").status_code == 200
    d = _detail(c, pid)
    assert d["situacao"] == "CALCULADA" and d["versao_atual"] == 1 and d["rubricas"]
    # checklist exigido para conferir, também pela tela da folha
    assert c.post(f"{run_url}/check/").status_code == 409
    _check_all(c, pid)
    assert _detail(c, pid)["situacao"] == "EM_CONFERENCIA"
    assert c.post(f"{run_url}/check/").status_code == 200
    assert _detail(c, pid)["situacao"] == "CONFERIDA"
    # fechar sem aprovar não pode; senha errada não aprova
    assert c.post(f"{run_url}/close/").status_code == 409
    assert c.post(f"{URL}/{pid}/aprovar/", {"password": "errada"}, format="json").status_code == 409
    assert c.post(f"{URL}/{pid}/aprovar/", {"password": PASSWORD}, format="json").status_code == 200
    assert _detail(c, pid)["situacao"] == "APROVADA"
    # recalcular invalida conferência e aprovação; o histórico fica
    run = PayrollRun.objects.get(pk=d["folha"]["id"])
    run.status = "CALCULADA"
    run.save(update_fields=["status"])
    assert c.post(f"{run_url}/calculate/").status_code == 200
    d = _detail(c, pid)
    assert d["versao_atual"] == 2 and d["aprovacao"] is None and d["situacao"] == "CALCULADA"
    assert d["atestos"] and all(a["invalidado_em"] for a in d["atestos"]) and len(d["versoes"]) == 2
    assert not any(i["marcado"] for i in d["checklist"])
    _check_all(c, pid)
    assert c.post(f"{run_url}/check/").status_code == 200
    assert c.post(f"{URL}/{pid}/aprovar/", {"password": PASSWORD}, format="json").status_code == 200
    assert c.post(f"{run_url}/close/").status_code == 200
    d = _detail(c, pid)
    assert d["situacao"] == "FECHADA"
    assert len([a for a in d["anexos"] if a["arquivo"].endswith(".pdf")]) == len(demonstrativos.KINDS)  # demonstrativos automáticos
    for tipo in demonstrativos.KINDS:
        r = c.get(f"{URL}/{pid}/demonstrativo/{tipo}/")
        assert r.status_code == 200 and r.content[:4] == b"%PDF"
    # instrução financeira: registro sem documento é recusado; não é necessário sistema contábil integrado
    assert c.post(f"{URL}/{pid}/registros/", {"tipo": "EMPENHO"}, format="multipart").status_code == 409
    _record(c, pid, "EMPENHO")
    assert _detail(c, pid)["situacao"] == "INSTRUCAO"
    # encerramento bloqueado sem pagamento comprovado
    r = c.post(f"{URL}/{pid}/encerrar/", {"password": PASSWORD, "despacho": "Encerrado após conferência."}, format="json")
    assert r.status_code == 409 and "Pagamento comprovado" in r.json()["detail"]
    liquido = PayrollRun.objects.get(pk=d["folha"]["id"]).totals["liquido"]
    # comprovante que não fecha com o líquido é recusado; fechando, a folha fica PAGA
    _record(c, pid, "COMPROVANTE_PAGAMENTO", valor="1.00")
    assert c.post(f"{URL}/{pid}/pagamento-externo/", {"password": PASSWORD, "data": "2026-01-30"}, format="json").status_code == 409
    rec = [x for x in _detail(c, pid)["registros"] if x["tipo"] == "COMPROVANTE_PAGAMENTO"][0]
    assert c.post(f"{URL}/{pid}/registros/{rec['id']}/cancelar/", {"justificativa": "Valor digitado errado."}, format="json").status_code == 200
    _record(c, pid, "COMPROVANTE_PAGAMENTO", valor=liquido)
    assert c.post(f"{URL}/{pid}/pagamento-externo/", {"password": PASSWORD, "data": "2026-01-30"}, format="json").status_code == 200
    assert _detail(c, pid)["situacao"] == "COMPROVADO"
    _record(c, pid, "LIQUIDACAO")
    _record(c, pid, "ORDEM_PAGAMENTO")
    r = c.post(f"{URL}/{pid}/encerrar/", {"password": PASSWORD, "despacho": "Encerrado após conferência."}, format="json")
    assert r.status_code == 200, r.json()
    d = _detail(c, pid)
    assert d["situacao"] == "CONCLUIDA" and d["concluido"]
    # folha do processo concluído não reabre sem controle
    run.refresh_from_db()
    run.status = "FECHADA"
    run.save(update_fields=["status"])
    assert c.post(f"{run_url}/reopen/", {"justification": "Tentativa de correção"}, format="json").status_code == 409


def test_folha_e_tipo_de_processo_do_protocolo(institution, master, client_for, folha):  # noqa: F811
    c = client_for(master)
    _benefit(institution, folha)
    tipos = c.get("/api/v1/protocol/process-types/?ativos=1&page_size=200").json()["results"]
    tipo = next(t for t in tipos if t["is_payroll"])
    assert tipo["name"] == "Folha de Pagamento"
    sector = _sector(institution)
    # abrir pelo formulário comum é recusado: precisa da competência e da folha
    r = c.post("/api/v1/protocol/processes/", {"process_type": tipo["id"], "sector": str(sector.pk), "subject": "Folha", "interested_name": "Instituto"}, format="json")
    assert r.status_code == 409
    r = c.post(f"{URL}/", {"categoria": "BENEFICIOS", "modalidade": "MENSAL", "ano": 2026, "mes": 1, "massa": str(folha.pk), "setor": str(sector.pk),
                           "prioridade": "ALTA", "numero_externo": "EXT-1", "descricao": "Folha de janeiro"}, format="json")
    assert r.status_code == 201, r.json()
    proc = c.get(f"/api/v1/protocol/processes/{r.json()['processo_id']}/").json()
    assert proc["folha_processo"] == r.json()["id"] and proc["process_type"] == tipo["id"]
    assert proc["priority"] == "ALTA" and proc["external_number"] == "EXT-1"
    # um processo comum não tem folha; concluir o de folha pelo Protocolo não pula o encerramento
    texto = {"text": "Tentativa de concluir pelo Protocolo."}
    assert c.post(f"/api/v1/protocol/processes/{proc['id']}/conclude/", texto, format="json").status_code == 409
    # sem cálculo, aberto por engano: pode arquivar; calculada, não
    run = _detail(c, r.json()["id"])["folha"]["id"]
    assert c.post(f"/api/v1/folha/folhas/{run}/calculate/").status_code == 200
    assert c.post(f"/api/v1/protocol/processes/{proc['id']}/archive/", texto, format="json").status_code == 409


def test_vincular_folha_ja_gerada_nao_recalcula(institution, master, client_for, folha):  # noqa: F811
    c = client_for(master)
    _benefit(institution, folha)
    run = folha_services.open_run(institution, year=2026, month=1, payroll_group=folha)
    run = folha_services.calculate(run)
    folha_services.check(run, master)
    run = folha_services.close(run, master)  # sem processo: fluxo antigo continua
    before = run.calculated_at
    r = c.post(f"{URL}/", {"folha": str(run.pk), "folha_tipo": "BENEFICIOS", "setor": str(_sector(institution).pk)}, format="json")
    assert r.status_code == 201, r.json()
    d = _detail(c, r.json()["id"])
    run.refresh_from_db()
    assert run.calculated_at == before and d["situacao"] == "FECHADA" and d["versao_atual"] == 1
    assert len(d["anexos"]) == len(demonstrativos.KINDS)
    assert c.post(f"{URL}/", {"folha": str(run.pk), "folha_tipo": "BENEFICIOS", "setor": str(_sector(institution).pk)}, format="json").status_code == 409


def _supplement(c, inst, group, motivo="Revisão do benefício conforme parecer fictício.", referencia="01/2026"):
    r = c.post(f"{URL}/suplementar/", {"categoria": "BENEFICIOS", "ano": 2026, "mes": 1, "massa": str(group.pk), "setor": str(_sector(inst).pk),
                                       "tipo": "REVISAO", "motivo": motivo, "fundamento": "Portaria fictícia 1/2026", "documento": "Parecer fictício 1/2026",
                                       "referencia_de": referencia, "referencia_ate": referencia}, format="json")
    assert r.status_code == 201, r.json()
    return r.json()["id"]


def test_modalidade_escolhida_na_abertura_da_suplementar(institution, master, client_for, folha):  # noqa: F811
    c = client_for(master)
    base = {"categoria": "BENEFICIOS", "ano": 2026, "mes": 1, "massa": str(folha.pk), "setor": str(_sector(institution).pk), "motivo": "Motivo fictício da suplementar.",
            "fundamento": "Portaria fictícia", "documento": "Parecer fictício", "referencia_de": "01/2026", "referencia_ate": "01/2026"}
    sup = c.post(f"{URL}/suplementar/", {**base, "modalidade": "SUPLEMENTAR", "tipo": "DIFERENCAS"}, format="json").json()["id"]
    assert _detail(c, sup)["modalidade"] == "SUPLEMENTAR"
    dif = c.post(f"{URL}/suplementar/", {**base, "modalidade": "DIFERENCAS", "tipo": "REVISAO"}, format="json").json()["id"]
    assert _detail(c, dif)["modalidade"] == "DIFERENCAS" and _detail(c, dif)["sequencia"] == 2


def test_suplementar_de_beneficios_sem_duplicar(institution, master, client_for, folha):  # noqa: F811
    c = client_for(master)
    b1 = _benefit(institution, folha, 1)
    b2 = _benefit(institution, folha, 2, "3000.00")
    pid = _open(c, institution, folha)
    main = _detail(c, pid)["folha"]["id"]
    # justificativas obrigatórias
    assert c.post(f"{URL}/suplementar/", {"categoria": "BENEFICIOS", "ano": 2026, "mes": 1, "massa": str(folha.pk), "tipo": "REVISAO", "motivo": "x"}, format="json").status_code == 409
    sid = _supplement(c, institution, folha)
    s = _detail(c, sid)
    assert s["principal"]["id"] == pid and s["folha"]["kind"] == "SUPLEMENTAR" and s["sequencia"] == 1
    assert [x["id"] for x in _detail(c, pid)["suplementares"]] == [sid]
    sup_url = f"/api/v1/folha/folhas/{s['folha']['id']}"
    line = {"beneficiario": str(b1.pk), "rubrica": "0050", "valor": "1000,00", "referencia": "01/2026", "descricao": "Diferença de janeiro"}
    from apps.folha.models import Rubric

    code = Rubric.objects.filter(institution=institution, calc="MANUAL", kind="PROVENTO", inc_ir=True).first().code
    line["rubrica"] = code
    r = c.post(f"{URL}/{sid}/linhas/", line, format="json")
    assert r.status_code == 201, r.json()
    # mesma rubrica/competência: duplicidade só com justificativa
    assert c.post(f"{URL}/{sid}/linhas/", line, format="json").status_code == 409
    # a suplementar não calcula antes de a folha mensal fechar (o IRRF soma o mês)
    assert c.post(f"{sup_url}/calculate/").status_code == 409
    _close(c, pid, f"/api/v1/folha/folhas/{main}")
    main_entry = PayrollEntry.objects.get(run_id=main, benefit=b1)
    ir_main = sum((i.amount for i in main_entry.items.all() if i.rubric.calc == "IRRF"), Decimal(0))
    r = c.post(f"{sup_url}/calculate/")
    assert r.status_code == 200, r.json()
    run = PayrollRun.objects.get(pk=s["folha"]["id"])
    assert run.entries.count() == 1  # só o contemplado: não repete a folha inteira
    slip = run.entries.get()
    items = {i.rubric.calc: i.amount for i in slip.items.all()}
    assert set(items) == {"MANUAL", "CONTRIB_RPPS", "IRRF"}  # sem rubricas permanentes
    assert items["MANUAL"] == Decimal("1000.00")
    # IRRF incremental: mês inteiro menos o já retido, nunca a tabela de novo sobre R$ 1.000
    assert slip.memory["irrf"]["ja_retido_no_mes"] == str(ir_main) and items["IRRF"] > 0
    # o IRRF total do mês é o mesmo de uma tabela única sobre a soma (mensal + suplementar)
    from apps.folha.tax import IrTable, compute_ir

    main_contrib = sum((i.amount for i in main_entry.items.all() if i.rubric.calc == "CONTRIB_RPPS"), Decimal(0))
    unica = compute_ir(IrTable.load(institution, date(2026, 1, 1)), taxable=Decimal("10000.00"), pension_income=Decimal("10000.00"),
                       contribution=main_contrib + items["CONTRIB_RPPS"], dependents=0, alimony=Decimal(0), over_65=False, molestia=False)
    assert ir_main + items["IRRF"] == unica.tax
    # alterar a relação invalida o cálculo
    assert c.post(f"{URL}/{sid}/linhas/", {**line, "beneficiario": str(b2.pk)}, format="json").status_code == 201
    run.refresh_from_db()
    assert run.status == "ABERTA" and run.entries.count() == 0
    # mais de uma suplementar na competência, com número próprio
    sid2 = _supplement(c, institution, folha, motivo="Valores não pagos anteriormente (fictício).")
    assert _detail(c, sid2)["sequencia"] == 2
    # a mensal com suplementar calculada não reabre; lançamento da suplementar não entra na mensal seguinte
    assert c.post(f"{sup_url}/calculate/").status_code == 200
    assert c.post(f"/api/v1/folha/folhas/{main}/reopen/", {"justification": "Tentativa com suplementar"}, format="json").status_code == 409
    feb = folha_services.calculate(folha_services.open_run(institution, year=2026, month=2, payroll_group=folha))
    assert not any(i.source_entry_id for e in feb.entries.all() for i in e.items.all() if i.rubric.calc == "MANUAL")
    assert Entry.objects.filter(supplement_run=run).count() == 2


def test_diferenca_na_suplementar_nao_vai_para_a_mensal(institution, master, client_for, folha):  # noqa: F811
    c = client_for(master)
    b = _benefit(institution, folha)
    pid = _open(c, institution, folha)
    _close(c, pid, f"/api/v1/folha/folhas/{_detail(c, pid)['folha']['id']}")
    d = Difference.objects.create(institution=institution, benefit=b, reason="Decisão fictícia", start=date(2026, 1, 1), end=date(2026, 1, 1),
                                  new_amount=Decimal("9500"), total=Decimal("500"), pay_from=date(2026, 2, 1),
                                  months=[{"competencia": "2026-01", "tipo": "MENSAL", "diferenca": "500.00", "contribuicao": "70.00"}])
    sid = _supplement(c, institution, folha)
    assert any(x["id"] == str(d.pk) for x in _detail(c, sid)["linhas"]["diferencas"])
    assert c.post(f"{URL}/{sid}/diferenca/", {"diferenca": str(d.pk), "incluir": True}, format="json").status_code == 200
    run = PayrollRun.objects.get(pk=_detail(c, sid)["folha"]["id"])
    run = folha_services.calculate(run)
    assert any(i.rubric.calc == "RETROATIVO" for i in run.entries.get().items.all())
    d.refresh_from_db()
    assert d.paid_run_id == run.pk
    # outra suplementar não pega a mesma diferença
    sid2 = _supplement(c, institution, folha, motivo="Outra suplementar fictícia do mês.")
    assert c.post(f"{URL}/{sid2}/diferenca/", {"diferenca": str(d.pk), "incluir": True}, format="json").status_code == 409
    # a mensal de fevereiro não paga de novo
    feb = folha_services.calculate(folha_services.open_run(institution, year=2026, month=2, payroll_group=folha))
    assert not any(i.rubric.calc == "RETROATIVO" for e in feb.entries.all() for i in e.items.all())


def test_suplementar_dos_ativos(institution, master, client_for, folha):  # noqa: F811
    from apps.pessoal.models import ActiveRubric
    from apps.pessoal.services import ensure_default_rubrics

    c = client_for(master)
    organ, links = _cenario(institution)
    ensure_default_rubrics(institution)
    r = c.post(f"{URL}/", {"categoria": "ATIVOS", "modalidade": "MENSAL", "ano": 2026, "mes": 1, "orgao": str(organ.pk), "setor": str(_sector(institution).pk)}, format="json")
    assert r.status_code == 201, r.json()
    pid = r.json()["id"]
    main = _detail(c, pid)["folha"]["id"]
    base = f"/api/v1/ativos/folhas/{main}"
    assert c.post(f"{base}/calcular/").status_code == 200
    _check_all(c, pid)
    assert c.post(f"{base}/conferir/").status_code == 200
    assert c.post(f"{base}/fechar/").status_code == 409  # precisa aprovar no processo
    assert c.post(f"{URL}/{pid}/aprovar/", {"password": PASSWORD}, format="json").status_code == 200
    assert c.post(f"{base}/fechar/").status_code == 200
    # abrir suplementar por fora do processo é recusado
    assert c.post("/api/v1/ativos/folhas/", {"orgao": str(organ.pk), "ano": 2026, "mes": 1, "tipo": "SUPLEMENTAR"}, format="json").status_code == 409
    r = c.post(f"{URL}/suplementar/", {"categoria": "ATIVOS", "ano": 2026, "mes": 1, "orgao": str(organ.pk), "setor": str(_sector(institution).pk), "tipo": "NAO_PAGO",
                                       "motivo": "Gratificação não paga em janeiro (fictício).", "fundamento": "Portaria fictícia", "documento": "Ofício fictício",
                                       "referencia_de": "01/2026", "referencia_ate": "01/2026"}, format="json")
    assert r.status_code == 201, r.json()
    sid = r.json()["id"]
    rub = ActiveRubric.objects.filter(institution=institution, calc="LANCAMENTO", kind="PROVENTO", inc_rpps=True).first()
    r = c.post(f"{URL}/{sid}/linhas/", {"beneficiario": str(links["5001"].pk), "rubrica": rub.code, "valor": "500.00", "referencia": "01/2026"}, format="json")
    assert r.status_code == 201, r.json()
    sup = _detail(c, sid)["folha"]["id"]
    r = c.post(f"/api/v1/ativos/folhas/{sup}/calcular/")
    assert r.status_code == 200, r.json()
    slips = ActivePayslip.objects.filter(run_id=sup)
    assert slips.count() == 1  # só o contemplado, sem vencimento de novo
    codes = {i.rubric.calc: i.amount for i in slips.get().items.all()}
    assert "VENCIMENTO" not in codes and codes["LANCAMENTO"] == Decimal("500.00")
    assert codes["CONTRIB_RPPS"] == Decimal("70.00")  # 14% do acréscimo
    assert slips.get().rpps_base == Decimal("500.00")
