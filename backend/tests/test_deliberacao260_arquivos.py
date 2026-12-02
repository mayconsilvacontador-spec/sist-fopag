"""Arquivos de importação da Deliberação TCE-RJ 260 (SIGFIS, leiaute 2014): reprodução EXATA do exemplo fictício
(processo 000001/2026 — José Carlos Fictício Andrade) e conferência das posições do documento oficial."""
import io
import zipfile
from datetime import date
from decimal import Decimal

from django.utils import timezone

from apps.cadastros.models import Ente, Organ, Position, Workplace
from apps.concessao import del260
from apps.concessao.models import Concession, Parcel
from apps.employment.models import EmploymentLink
from apps.people.models import Address, Person
from apps.previdencia.models import Averbacao, ContributionSalary
from apps.protocolo.models import Process, ProcessType, Sector

KEY = "0501 1011001      1000001/2026         "


def P(*pairs):
    """Monta a linha esperada a partir de (valor, largura, alinhamento) — independente do gerador."""
    out = ""
    for v, n, *al in pairs:
        out += v.rjust(n) if al and al[0] == "r" else v.ljust(n)
    return out


EXPECTED = {
    "AtoApos.txt": KEY + P(
        ("José Carlos Fictício Andrade", 100), ("Rua Tiradentes", 50), ("55", 6, "r"), ("", 50), ("Barra Mansa", 30),
        ("Brasil", 20), ("RJ", 2), ("27300000", 8), ("1", 1), ("10031958", 8), ("10059881704", 11), ("Nível III", 50),
        ("Secretaria de Administração", 50), ("3", 1), ("04011988", 8), ("04011988", 8),
        ("Agente Administrativo", 50), ("01", 2), ("Portaria", 20), ("30102026", 8), ("001/2026", 20),
        ("Art. 6º da EC 41/2003", 100), ("30102026", 8), ("30102026", 8),
        ("Diário Oficial do Município nº 501 (fictício)", 50), ("3", 1), ("", 8), ("", 100), ("", 100),
        ("122025", 6), ("0000000000504854", 16), ("0000000000000000", 16), ("", 5), ("022026", 6),
        ("0000000000504854", 16), ("", 1), ("", 6), ("", 100), ("", 8), ("", 1), ("", 20), ("", 20)),
    "TempServAntes.txt": KEY + "010219783112198701  36210",
    "TempServApos.txt": KEY + "040119883112202505 138770",
    "FictoFer.txt": KEY + "04011996",
    "FictoLic.txt": KEY + "0401198803011998  2  90",
    "UltRemun.txt": KEY + P(("Remuneração de contr", 20), ("Última remuneração até a data-base do cálculo", 100),
                            ("Vencimento", 10), ("", 6), ("0000000000504854", 16)),
    "Provento.txt": KEY + P(("Proventos integrais", 20), ("Art. 6º da EC 41/2003", 100), ("Vencimento", 10),
                            ("", 5), ("", 6), ("0000000000504854", 16)),
}


def _cenario(inst):
    inst.sigfis_code = "0501"
    inst.save(update_fields=["sigfis_code"])
    p = Person.objects.create(institution=inst, cpf="10059881704", name="José Carlos Fictício Andrade",
                              birth_date=date(1958, 3, 10), sex=2)
    Address.objects.create(institution=inst, person=p, street="Rua Tiradentes", number="55", city="Barra Mansa",
                           uf="RJ", cep="27300000", country="Brasil", valid_from=date(2000, 1, 1))
    organ = Organ.objects.create(institution=inst, ente=Ente.objects.create(institution=inst, name="M"),
                                 name="Prefeitura (fictícia)", sigfis_code="101")
    link = EmploymentLink.objects.create(
        institution=inst, person=p, organ=organ, position=Position.objects.create(institution=inst, name="Agente Administrativo"),
        workplace=Workplace.objects.create(institution=inst, organ=organ, name="Secretaria de Administração"),
        registration="1001", class_level="Nível III", admission_form=3, public_service_start=date(1988, 1, 4),
        ente_start=date(1988, 1, 4), position_start=date(1988, 1, 4), status="APOSENTADO", end_date=date(2025, 12, 31))
    Averbacao.objects.create(institution=inst, person=p, nature="01", issuer="INSS", start_date=date(1978, 2, 1),
                             end_date=date(1987, 12, 31), certified_days=3621)
    sector = Sector.objects.create(institution=inst, name="Benefícios", code="BEN")
    proc = Process.objects.create(institution=inst, number=1, year=2026, subject="Aposentadoria", interested=p,
                                  process_type=ProcessType.objects.create(institution=inst, name="Aposentadoria"),
                                  interested_name=p.name, current_sector=sector, opened_at=timezone.now(),
                                  opened_date=date(2026, 10, 1), deadline_days=60, due_date=date(2026, 12, 1))
    c = Concession.objects.create(
        institution=inst, process=proc, kind="APOSENTADORIA", person=p, link=link, stage="IMPLANTADO", modality=2,
        act_nature="PORTARIA", act_number="001/2026", act_date=date(2026, 10, 30), legal_basis="Art. 6º da EC 41/2003",
        request_date=date(2026, 10, 30), publication_date=date(2026, 10, 30),
        publication_media="Diário Oficial do Município nº 501 (fictício)", validity_class=3,
        validity_date=date(2026, 1, 1), total=Decimal("5048.54"), integralidade=True, paridade=True,
        ficto_ferias=[{"competencia": "1996-01-04"}],
        ficto_licencas=[{"inicio": "1988-01-04", "fim": "1998-01-03", "periodos": "2", "premio_dias": "90"}])
    Parcel.objects.create(institution=inst, concession=c, kind="REMUNERACAO", name="Remuneração de contribuição",
                          legal_basis="Última remuneração até a data-base do cálculo", correlation="Vencimento",
                          amount=Decimal("5048.54"))
    Parcel.objects.create(institution=inst, concession=c, kind="PROVENTO", name="Proventos integrais",
                          legal_basis="Art. 6º da EC 41/2003", correlation="Vencimento", amount=Decimal("5048.54"))
    for comp, value in ((date(1994, 7, 1), "923.62"), (date(2026, 8, 1), "5200.00")):
        ContributionSalary.objects.create(institution=inst, person=p, competence=comp, regime="RPPS", amount=Decimal(value))
    return c


def test_reproduz_exemplo_oficial(institution, master, consulta, client_for):
    c = _cenario(institution)
    data = del260.build(c)
    assert data["faltando"] == [] and data["avisos"] == [], data
    files = data["arquivos"]
    for name, line in EXPECTED.items():
        assert files[name] == line + "\r\n", (name, files[name], line)
    assert files["SalContr.txt"].split("\r\n")[:2] == [KEY + "07199410000000000092362", KEY + "08202610000000000520000"]
    assert list(files) == [n for n in del260.ORDER if n in files]  # ordem de importação do SIGFIS

    # ZIP em Latin-1 com CR+LF e LEIA-ME
    cl = client_for(master)
    r = cl.get(f"/api/v1/concessoes/{c.pk}/deliberacao260/zip/")
    assert r.status_code == 200 and r["Content-Type"] == "application/zip"
    z = zipfile.ZipFile(io.BytesIO(r.content))
    names = {n.split("/")[-1]: n for n in z.namelist()}
    assert set(EXPECTED) | {"SalContr.txt", "LEIA-ME.txt"} == set(names)
    raw = z.read(names["AtoApos.txt"])
    assert raw.endswith(b"\r\n") and raw.decode("latin-1").rstrip("\r\n") == EXPECTED["AtoApos.txt"]
    assert "Ordem de importação no SIGFIS: AtoApos.txt, TempServAntes.txt" in z.read(names["LEIA-ME.txt"]).decode("latin-1")

    # conferência na tela e dados complementares (modalidade do TCE, acumulações)
    info = cl.get(f"/api/v1/concessoes/{c.pk}/deliberacao260/").json()
    assert info["modalidade_sugerida"] == "01" and info["arquivos"]["SalContr.txt"] == 2
    assert client_for(consulta).post(f"/api/v1/concessoes/{c.pk}/deliberacao260/dados/", {}, format="json").status_code == 403
    r = cl.post(f"/api/v1/concessoes/{c.pk}/deliberacao260/dados/",
                {"modalidade": "08", "acumulacoes": [{"orgao": "Estado (fictício)", "matricula": "77", "municipio":
                                                      "Rio de Janeiro", "cargo": "Professor"}],
                 "ficto_ferias": c.ficto_ferias, "ficto_licencas": c.ficto_licencas}, format="json")
    assert r.status_code == 200
    files = del260.build(Concession.objects.get(pk=c.pk))["arquivos"]
    assert files["AtoApos.txt"][492:494] == "08"  # posições 493-494
    assert files["Acumula.txt"].rstrip("\r\n") == KEY + P(("Estado (fictício)", 50), ("77", 10), ("Rio de Janeiro", 30),
                                                          ("Professor", 50))


def test_falta_codigo_sigfis(institution, master):
    c = _cenario(institution)
    institution.sigfis_code = ""
    institution.save(update_fields=["sigfis_code"])
    c.refresh_from_db()
    data = del260.build(c)
    assert data["arquivos"] == {} and any("unidade gestora" in m for m in data["faltando"])



def test_completar_vinculo_e_sigfis_na_tela(institution, master, consulta, client_for):
    """Só Deliberação 260 sem vínculo: a equipe informa ali o código SIGFIS, o órgão e a matrícula e o ZIP sai."""
    c = _cenario(institution)
    institution.sigfis_code = ""
    institution.save(update_fields=["sigfis_code"])
    organ = Organ.objects.create(institution=institution, ente=c.link.organ.ente, name="Prefeitura 2 (fictícia)")
    c.link = None
    c.save(update_fields=["link"])
    url = f"/api/v1/concessoes/{c.pk}/deliberacao260/"
    cl = client_for(master)
    info = cl.get(url).json()
    assert any("Vínculo" in m for m in info["faltando"]) and info["vinculo"]["opcoes"]  # o vínculo antigo da pessoa
    body = {"sigfis_ug": "0501", "orgao": str(organ.pk), "matricula": "2056", "cargo": "Servente",
            "admissao": "2004-03-12", "sigfis_orgao": "0777"}
    assert client_for(consulta).post(url + "completar/", body, format="json").status_code == 403
    r = cl.post(url + "completar/", body, format="json")
    assert r.status_code == 200 and r.json()["faltando"] == [], r.json()
    c.refresh_from_db()
    assert c.link.registration == "2056" and c.link.status == "APOSENTADO" and c.link.organ.sigfis_code == "0777"
    assert cl.get(url + "zip/").status_code == 200



def test_importa_salarios_por_planilha_excel(institution, master, client_for):
    """Modelo Excel → preenchido → importado: o SalContr.txt passa a sair na Deliberação 260."""
    import io

    import openpyxl

    from apps.previdencia.models import ContributionSalary

    c = _cenario(institution)
    ContributionSalary.objects.filter(person=c.person).delete()
    cl = client_for(master)
    modelo = cl.get("/api/v1/previdencia/salarios/modelo/")
    assert modelo.status_code == 200 and modelo.content[:2] == b"PK"
    wb = openpyxl.load_workbook(io.BytesIO(modelo.content))
    ws = wb["SALARIOS"]
    ws.delete_rows(2)
    ws.append(["08/1994", "1.234,56", "RPPS", ""])
    ws.append([date(1994, 9, 1), 1300.5, "", ""])
    ws.append(["13/1994", "10,00", "", ""])  # competência inválida → erro da linha, o resto entra
    buf = io.BytesIO()
    wb.save(buf)
    buf.seek(0)
    buf.name = "salarios.xlsx"
    r = cl.post("/api/v1/previdencia/salarios/import/", {"person": str(c.person_id), "file": buf}, format="multipart")
    assert r.status_code == 200 and r.json()["incluidos"] == 2 and len(r.json()["erros"]) == 1, r.json()
    assert ContributionSalary.objects.get(person=c.person, competence=date(1994, 9, 1)).amount == Decimal("1300.50")
    info = cl.get(f"/api/v1/concessoes/{c.pk}/deliberacao260/").json()
    assert info["salarios"] == 2 and "SalContr.txt" in info["arquivos"]



def test_ultima_remuneracao_pelo_contracheque_da_atividade(institution, master, consulta, client_for):
    """Processo digitalizado: o UltRemun.txt sai das parcelas marcadas no contracheque da época de atividade."""
    from apps.leitura.models import FileStatus, JobStatus, ReadingFile, ReadingJob
    from apps.leitura.services import _decorate

    c = _cenario(institution)
    c.parcels.filter(kind="REMUNERACAO").delete()
    c.analysis = {"origem": "PROCESSO_DIGITALIZADO"}
    c.save(update_fields=["analysis"])
    job = ReadingJob.objects.create(institution=institution, title="Processo fictício", status=JobStatus.APLICADO, person=c.person)
    rf = ReadingFile.objects.create(institution=institution, job=job, file_name="p.pdf", file_size=1, sha256="x", status=FileStatus.LIDO)
    cheque = {"tipo": "CONTRACHEQUE", "titulo": "", "pagina_inicial": 11, "pagina_final": 11, "observacoes": "",
              "legibilidade": "boa", "uso": "atividade", "frequencia": [],
              "campos": [{"chave": "contracheque.competencia", "valor": "2023-07", "pagina": 11, "trecho": "", "confianca": "alta"},
                         {"chave": "contracheque.total_proventos", "valor": "2783.36", "pagina": 11, "trecho": "", "confianca": "alta"}],
              "rubricas": [{"codigo": "1001", "descricao": "VENCIMENTO", "natureza": "provento", "valor": "1546.31"},
                           {"codigo": "1018", "descricao": "TRIÊNIO", "natureza": "provento", "valor": "541.21"},
                           {"codigo": "1711", "descricao": "1/3 DE FERIAS", "natureza": "provento", "valor": "695.84"},
                           {"codigo": "2005", "descricao": "BASE PREVI", "natureza": "desconto", "valor": "2087.52"}]}
    rf.result = _decorate(rf, {"documentos": [cheque]})
    rf.save()
    url = f"/api/v1/concessoes/{c.pk}/deliberacao260/"
    cl = client_for(master)
    ch = cl.get(url + "ultima-remuneracao/").json()["contracheques"][0]
    assert ch["base_previdencia"] == "2087.52" and not ch["incompleto"]
    assert [r["sugerido"] for r in ch["rubricas"]] == [True, True, False]  # 1/3 de férias é eventual
    parcelas = [{"nome": r["descricao"], "valor": r["valor"], "fundamentacao": "Contracheque 07/2023"}
                for r in ch["rubricas"] if r["sugerido"]]
    assert client_for(consulta).post(url + "ultima-remuneracao/", {"parcelas": parcelas}, format="json").status_code == 403
    r = cl.post(url + "ultima-remuneracao/", {"parcelas": parcelas}, format="json")
    assert r.status_code == 200 and r.json()["parcelas"] == 2
    data = del260.build(c)
    assert "UltRemun.txt" in data["arquivos"] and data["arquivos"]["UltRemun.txt"].count(chr(13) + chr(10)) == 2



def test_criticas_do_manual_fatima(institution, master, consulta, client_for):
    """Passo a passo com as críticas do manual FATIMA: erro bloqueia, alerta não; gravar um passo refaz a conferência."""
    c = _cenario(institution)
    url = f"/api/v1/concessoes/{c.pk}/deliberacao260/"
    cl = client_for(master)
    r = cl.get(url + "revisao/").json()
    assert [p["titulo"] for p in r["passos"]][:3] == ["Informações iniciais", "Tempo de contribuição", "Última remuneração"]
    by = {p["numero"]: [k["campo"] for k in p["criticas"]] for p in r["passos"]}
    assert "Fundamentação da data de validade" in by[1]  # obrigatória (manual II-7)
    assert "Mês e ano" in by[3]  # competência da última remuneração
    assert "Acumulação" in by[7]  # "não há acumulação" tem de ser marcado
    assert r["erros"] > 0 and r["passos"][10]["status"] == "erro"  # 11 = Pendências
    assert all(k["manual"] for p in r["passos"] for k in p["criticas"])  # cada crítica aponta a página do manual
    # quem só consulta não grava
    assert client_for(consulta).post(url + "passo/", {"sem_acumulacao": True}, format="json").status_code == 403
    # dados próprios da Deliberação gravam sempre; os do ato só em concessão de processo digitalizado
    r = cl.post(url + "passo/", {"sem_acumulacao": True, "ultima_remuneracao_competencia": "2025-12"}, format="json").json()
    by = {p["numero"]: [k["campo"] for k in p["criticas"]] for p in r["passos"]}
    assert "Acumulação" not in by[7] and "Mês e ano" not in by[3]
    assert cl.post(url + "passo/", {"validade_fundamento": "Art. 1º"}, format="json").status_code == 409
    c.analysis = {"origem": "PROCESSO_DIGITALIZADO"}
    c.save(update_fields=["analysis"])
    r = cl.post(url + "passo/", {"validade_fundamento": "Art. 1º da Lei fictícia", "integralidade": False,  # pela média
                                "proventos": [{"nome": "Parcela Única (MÉDIA)", "valor": "5.048,54",
                                               "fundamentacao": "Art. 1º", "correlacao": "Média"}]}, format="json").json()
    assert "Fundamentação da data de validade" not in [k["campo"] for k in r["passos"][0]["criticas"]]
    assert not any(k["campo"] in ("Parcelas",) for k in r["passos"][4]["criticas"])


def test_deliberacao_sai_preenchida_pela_leitura(institution):
    """O que a leitura achou vira dado da Deliberação 260 (só o que estava vazio): a equipe só confere."""
    from apps.leitura.models import FileStatus, JobStatus, ReadingFile, ReadingJob
    from apps.leitura.services import _decorate
    from apps.previdencia.models import ContributionSalary

    c = _cenario(institution)
    c.parcels.filter(kind="REMUNERACAO").delete()
    c.validity_legal_basis = ""
    c.analysis = {"origem": "PROCESSO_DIGITALIZADO"}
    c.save(update_fields=["analysis", "validity_legal_basis"])
    ContributionSalary.objects.filter(person=c.person).delete()

    def campo(k, v, pg):
        return {"chave": k, "valor": v, "pagina": pg, "trecho": "", "confianca": "alta"}

    docs = [
        {"tipo": "CONTRACHEQUE", "titulo": "", "pagina_inicial": 8, "pagina_final": 8, "observacoes": "", "legibilidade": "boa",
         "uso": "atividade", "frequencia": [], "campos": [campo("contracheque.competencia", "2025-12", 8),
                                                         campo("contracheque.total_proventos", "5048.54", 8)],
         "rubricas": [{"codigo": "1001", "descricao": "VENCIMENTO", "natureza": "provento", "valor": "4000.00"},
                      {"codigo": "1018", "descricao": "TRIENIO", "natureza": "provento", "valor": "1048.54"}]},
        {"tipo": "MEMORIA_CALCULO", "titulo": "", "pagina_inicial": 9, "pagina_final": 9, "observacoes": "", "legibilidade": "boa",
         "frequencia": [], "rubricas": [], "campos": [campo("calculo.media", "4100.00", 9), campo("calculo.fator", "0.8500", 9)]},
        {"tipo": "HISTORICO_CONTRIBUICOES", "titulo": "", "pagina_inicial": 5, "pagina_final": 6, "observacoes": "",
         "legibilidade": "boa", "frequencia": [], "rubricas": [], "campos": [], "salarios_ocr": False,
         "salarios": [{"competencia": "2010-01", "valor": "1500.00", "pagina": 5}, {"competencia": "2010-02", "valor": "1500.00", "pagina": 5}]},
        {"tipo": "DECLARACAO_ACUMULACAO", "titulo": "", "pagina_inicial": 4, "pagina_final": 4, "observacoes": "", "legibilidade": "boa",
         "frequencia": [], "rubricas": [], "campos": [campo("declaracao.acumula", "N", 4)]},
        {"tipo": "ATO", "titulo": "", "pagina_inicial": 10, "pagina_final": 10, "observacoes": "", "legibilidade": "boa",
         "frequencia": [], "rubricas": [], "campos": [campo("ato.vigencia", "Art. 3o do ato: vigência na data da publicação", 10)]},
    ]
    job = ReadingJob.objects.create(institution=institution, title="Processo fictício", status=JobStatus.APLICADO,
                                    person=c.person, concession=c)
    rf = ReadingFile.objects.create(institution=institution, job=job, file_name="p.pdf", file_size=1, sha256="y", status=FileStatus.LIDO)
    rf.result = _decorate(rf, {"documentos": docs})
    rf.save()
    c.validity_class = 1
    c.publication_date = c.validity_date
    c.save(update_fields=["validity_class", "publication_date"])

    done = del260.prefill_from_reading(c)
    c.refresh_from_db()
    assert [p.name for p in c.parcels.filter(kind="REMUNERACAO").order_by("created_at", "id")] == ["VENCIMENTO", "TRIENIO"]
    assert c.parcels.filter(kind="REMUNERACAO", correlation="ATS").exists()  # triênio = adicional por tempo de serviço
    assert c.del260_extra["ultima_remuneracao_competencia"] == "2025-12" and c.del260_extra["media"] == "4100.00"
    assert c.del260_extra["sem_acumulacao"] is True and c.calculation["fator"] == "0.8500"
    assert ContributionSalary.objects.filter(person=c.person).count() == 2
    assert "Art. 3o" in c.validity_legal_basis and len(done) >= 6
    assert del260.prefill_from_reading(c) == []  # rodar de novo não muda nada (nada é sobrescrito)
