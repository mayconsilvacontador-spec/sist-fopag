"""Remessa da Deliberação 260 por DIGITAÇÃO (sem PDF), forma de trabalho do RPPS, planilha de salários e relatório do
que falta — dados FICTÍCIOS."""
import io
from datetime import date

from openpyxl import Workbook, load_workbook

from apps.institutions.services import set_parameter
from apps.leitura.models import ReadingJob

URL = "/api/v1/leitura/leituras"
CFG = "/api/v1/deliberacao260/rpps/"


def _xlsx(rows):
    wb = Workbook()
    ws = wb.active
    ws.title = "SALARIOS"
    for r in rows:
        ws.append(r)
    buf = io.BytesIO()
    wb.save(buf)
    buf.seek(0)
    buf.name = "salarios.xlsx"
    return buf


def test_remessa_por_digitacao_do_inicio_ao_relatorio(institution, master, client_for):
    c = client_for(master)
    set_parameter(institution, "folha.aliquota_segurado", "0.11", date(1994, 7, 1))
    assert c.post(f"{URL}/", {"forma": "DIGITACAO", "titulo": "x"}, format="json").status_code == 409  # sem identificação
    r = c.post(f"{URL}/", {"forma": "DIGITACAO", "titulo": "Servidora Fictícia"}, format="json")
    assert r.status_code == 201, r.json()
    jid = r.json()["id"]
    job = ReadingJob.objects.get(pk=jid)
    assert job.mode == "DIGITACAO" and job.status == "CONFERENCIA" and not job.files.exists()
    assert r.json()["preenchimento"]["preenchidos"] == 0

    # relatório antes de digitar: tudo falta, e explica onde achar
    p = c.get(f"{URL}/{jid}/pendencias/").json()
    assert p["forma"] == "Digitação" and p["resumo"]["pronto"] is False
    nome = next(i for i in p["passos"][0]["itens"] if i["chave"] == "servidor.nome")
    assert nome["situacao"] == "FALTA" and nome["nota"]
    docs = p["passos"][-1]["itens"]
    assert all(d["situacao"] == "ANEXAR" for d in docs)
    assert not any(i["chave"] == "acumulacao.vinculos" for s in p["passos"] for i in s["itens"])  # só se acumular
    assert next(f for f in p["arquivos"] if f["arquivo"] == "Acumula.txt")["situacao"] == "NAO_SE_APLICA"  # sem PDF: os documentos são anexados direto no FATIMA

    for item, valor in (("servidor.nome", "Servidora Fictícia"), ("vinculo.matricula", "900123"),
                        ("vinculo.admissao", "15/03/2010"), ("ato.vigencia", "01/06/2010"),
                        ("processo.numero", "77/2024"), ("acumulacao", "SIM")):
        r = c.post(f"{URL}/{jid}/digitar/", {"item": item, "valor": valor}, format="json")
        assert r.status_code == 200, r.json()
    c.post(f"{URL}/{jid}/digitar/", {"item": "ultima.rubricas", "valor": "Vencimento base 1.000,00"}, format="json")

    # planilha modelo já traz os meses esperados: do ingresso (03/2010) ao mês anterior à validade (05/2010)
    wb = load_workbook(io.BytesIO(c.get(f"{URL}/{jid}/salarios/modelo/").content))
    assert [r[0] for r in wb["SALARIOS"].iter_rows(min_row=2, values_only=True)] == ["03/2010", "04/2010", "05/2010"]

    # importação é tudo ou nada
    bad = _xlsx([["COMPETENCIA", "VALOR", "TIPO"], ["03/2010", "1.000,00", "BASE"], ["13/2010", "10,00", "BASE"]])
    r = c.post(f"{URL}/{jid}/salarios/planilha/", {"arquivo": bad}, format="multipart")
    assert r.status_code == 409 and "Linha 3" in r.json()["detail"]
    assert not ReadingJob.objects.get(pk=jid).selections.get("salarios")
    ok = _xlsx([["COMPETENCIA", "VALOR", "TIPO"], ["03/2010", "1.000,00", "BASE"], ["04/2010", 110, "DESCONTO"], ["05/2010", None, "BASE"]])
    r = c.post(f"{URL}/{jid}/salarios/planilha/", {"arquivo": ok}, format="multipart")
    assert r.status_code == 200, r.json()
    assert r.json()["importados"] == 2
    grid = ReadingJob.objects.get(pk=jid).selections["salarios"]
    assert grid["2010-04"][0]["valor"] == "1000.00" and grid["2010-04"][0]["arquivo_nome"] == "planilha"  # 110 ÷ 11%

    p = c.get(f"{URL}/{jid}/pendencias/").json()
    sal = next(i for i in p["passos"][3]["itens"] if i["chave"] == "salarios")
    assert sal["situacao"] == "FALTA" and sal["faltando"] == ["05/2010"]
    acum = next(i for i in p["passos"][5]["itens"] if i["chave"] == "acumulacao")
    assert acum["situacao"] == "CONSTA"
    # acumula = SIM: os dados do outro vínculo passam a ser obrigatórios e vão para o Acumula.txt
    outro = next(i for i in p["passos"][5]["itens"] if i["chave"] == "acumulacao.vinculos")
    assert outro["obrigatorio"] and outro["situacao"] == "FALTA"
    assert next(f for f in p["arquivos"] if f["arquivo"] == "Acumula.txt")["situacao"] == "FALTA"
    r = c.post(f"{URL}/{jid}/digitar/", {"item": "acumulacao.vinculos", "valor": "Secretaria Fictícia | 4455"}, format="json")
    assert r.status_code == 409
    r = c.post(f"{URL}/{jid}/digitar/", {"item": "acumulacao.vinculos", "valor": "Secretaria Fictícia |  | Cidade | Médico"}, format="json")
    assert r.status_code == 409  # matrícula do outro vínculo é chave no leiaute
    r = c.post(f"{URL}/{jid}/digitar/", {"item": "acumulacao.vinculos",
                                         "valor": "Secretaria Fictícia de Saúde | 4455 | Cidade Fictícia | Médico"}, format="json")
    assert r.status_code == 200, r.json()
    p = c.get(f"{URL}/{jid}/pendencias/").json()
    assert next(f for f in p["arquivos"] if f["arquivo"] == "Acumula.txt")["situacao"] == "PRONTO"
    sal_file = next(f for f in p["arquivos"] if f["arquivo"] == "SalContr.txt")
    assert sal_file["situacao"] == "FALTA"
    tempo = next(f for f in p["arquivos"] if f["arquivo"] == "TempServAntes.txt")
    assert tempo["situacao"] == "NAO_SE_APLICA"

    c.post(f"{URL}/{jid}/salarios/mes/", {"competencia": "05/2010", "valor": "1.000,00"}, format="json")
    p = c.get(f"{URL}/{jid}/pendencias/").json()
    assert next(f for f in p["arquivos"] if f["arquivo"] == "SalContr.txt")["situacao"] == "PRONTO"

    r = c.get(f"{URL}/{jid}/pendencias/?formato=pdf")
    assert r.status_code == 200 and r.content.startswith(b"%PDF")

    # a lista mostra servidor, processo e, depois do download do ZIP, "arquivos gerados"
    row = next(j for j in c.get(f"{URL}/").json()["results"] if j["id"] == jid)
    assert row["servidor"] == "Servidora Fictícia" and row["processo_numero"] == "77/2024" and row["arquivos_gerados_em"] is None
    institution.sigfis_code = "0123"
    institution.save(update_fields=["sigfis_code"])
    r = c.get(f"{URL}/{jid}/arquivos-tce/?orgao=0456")
    assert r.status_code == 200, r.content[:300]
    import zipfile
    z = zipfile.ZipFile(io.BytesIO(r.content))
    acc = z.read("Acumula.txt").decode("latin-1").splitlines()[0]
    assert len(acc) == 179 and acc[39:89].rstrip() == "Secretaria Fictícia de Saúde" and acc[129:].rstrip() == "Médico"
    assert ReadingJob.objects.get(pk=jid).arquivos_gerados_em is not None


def test_forma_de_trabalho_do_rpps(institution, master, client_for):
    c = client_for(master)
    assert c.get(f"{URL}/forma-trabalho/").json()["forma"] == "AMBOS"
    assert c.post(CFG, {"secao": "forma", "forma": "XYZ"}, format="json").status_code == 409
    r = c.post(CFG, {"secao": "forma", "forma": "DIGITACAO"}, format="json")
    assert r.status_code == 200, r.json()
    assert next(s for s in r.json()["secoes"] if s["chave"] == "forma")["valores"]["forma"] == "DIGITACAO"
    # só digitação: o envio de PDF é recusado
    r = c.post(f"{URL}/", {"titulo": "Processo"}, format="multipart")
    assert r.status_code == 409 and "Só digitação" in r.json()["detail"]
    c.post(CFG, {"secao": "forma", "forma": "LEITOR"}, format="json")
    assert c.post(f"{URL}/", {"forma": "DIGITACAO", "titulo": "Servidor Fictício"}, format="json").status_code == 409
