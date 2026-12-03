"""Remessa do TCE montada pela busca nos documentos (checklist do FATIMA, salários da ficha financeira) — dados FICTÍCIOS."""
from datetime import date

from django.core.files.base import ContentFile

from apps.institutions.services import set_parameter
from apps.leitura import busca
from apps.leitura.models import ReadingFile, ReadingJob

URL = "/api/v1/leitura/leituras"


def ln(y, *chunks):
    """Linha no formato da leitura: chunks = (x0, texto); cada palavra recebe uma caixa proporcional."""
    cs = []
    for x0, t in chunks:
        words, x = [], x0
        for w in t.split():
            words.append([x, x + 6 * len(w), w])
            x += 6 * len(w) + 4
        cs.append({"t": t, "b": [x0, y, x - 4, y + 8], "c": 95, "w": words})
    return {"y": y, "x0": chunks[0][0], "texto": "   ".join(t for _, t in chunks), "chunks": cs}


MONTH_X = [200 + 45 * i for i in range(12)]


def ficha_anual():
    head = ln(60, (60, "FICHA FINANCEIRA ANUAL"), (500, "ANO DE 2025"))
    months = ln(100, *[(x, m) for x, m in zip(MONTH_X, ["Jan", "Fev", "Mar", "Abr", "Mai", "Jun", "Jul", "Ago", "Set", "Out", "Nov", "Dez"])],
                (760, "Total"))
    venc = ln(120, (60, "1 VENCIMENTO"), *[(x, "3.000,00") for x in MONTH_X], (760, "36.000,00"))
    prev = ln(140, (60, "3 DESCONTO PREVIDENCIA"), *[(x, "420,00") for x in MONTH_X], (760, "5.040,00"))
    return {"n": 1, "linhas": [head, months, venc, prev], "ocr": True, "tamanho": [842, 595], "rotacao": 90}


def folha_antiga():
    lines = [ln(40, (40, "PERIODO: Jan/2025 A Dez/2025"))]
    y = 60
    for mon, yr in (("Mar", "25"), ("Abr", "2B"), ("Mai", "25")):  # "2B": ano lido errado pelo OCR
        lines.append(ln(y, (40, f"ME {mon}/{yr} 001 VENCIM 0,00 3.000,00 510 PREV MUN 420,00 997 TT Venc 0,00 3.000,00")))
        y += 20
    return {"n": 2, "linhas": lines, "ocr": True, "tamanho": [842, 595]}


def identidade():
    return {"n": 1, "linhas": [ln(50, (40, "NOME: SERVIDORA FICTICIA DE TESTE")), ln(70, (40, "Data de nascimento: 15/03/1965")),
                               ln(90, (40, "CPF 529.982.247-25")), ln(110, (40, "Matricula 12345"))], "ocr": False, "tamanho": [595, 842]}


def _job(inst):
    job = ReadingJob.objects.create(institution=inst, title="Remessa fictícia", status="CONFERENCIA")
    for i, (name, pages, docs) in enumerate([
        ("ficha.pdf", [ficha_anual(), folha_antiga()], [{"tipo": "FICHA_FINANCEIRA", "tipo_display": "Ficha financeira", "pagina_inicial": 1, "pagina_final": 2}]),
        ("identidade.pdf", [identidade()], [{"tipo": "RG_CPF", "tipo_display": "Documento de identidade", "pagina_inicial": 1, "pagina_final": 1}]),
    ]):
        rf = ReadingFile(institution=inst, job=job, file_name=name, file_size=10, sha256="0" * 64, order=i, status="LIDO",
                         pages_total=len(pages), pages_done=len(pages), pages=pages, result={"documentos": docs})
        rf.file.save(name, ContentFile(b"%PDF-1.4 ficticio"), save=False)
        rf.save()
    return job


def test_meses_pela_coluna_e_pelo_bloco():
    page = ficha_anual()
    assert busca._year_of(page) == 2025
    cols = busca._month_columns(page, 3)
    assert [m for m, _ in cols] == list(range(1, 13))
    old = folha_antiga()
    marks = busca._file_markers([old])[2]
    assert [(y, m) for _, y, m, _ in marks] == [(2025, 3), (2025, 4), (2025, 5)]
    assert marks[1][3] is True  # ano lido errado: corrigido pela sequência e marcado para conferir
    assert busca._value_after(old["linhas"][1], ["prev", "mun"]).group(0) == "420,00"


def test_busca_checklist_e_salcontr(institution, master, client_for):
    from apps.cadastros.models import Ente, Organ

    set_parameter(institution, "folha.aliquota_segurado", "0.14", date(2020, 1, 1))
    institution.sigfis_code = "123"
    institution.save(update_fields=["sigfis_code"])
    Organ.objects.create(institution=institution, ente=Ente.objects.create(institution=institution, name="Município"),
                         name="Prefeitura fictícia", sigfis_code="45")
    job = _job(institution)
    c = client_for(master)
    base = f"{URL}/{job.pk}"
    ck = c.get(f"{base}/checklist/").json()
    assert ck["preenchidos"] == 0 and ck["indice"]["paginas"] == 3
    # busca do item: traz as datas do trecho; usar grava com a origem
    r = c.get(f"{base}/buscar/", {"q": "nascimento", "item": "servidor.nascimento"}).json()
    hit = r["resultados"][0]
    assert hit["valores"][0]["valor"] == "1965-03-15" and hit["documento"] == "Documento de identidade"
    r = c.post(f"{base}/selecionar/", {"item": "servidor.nascimento", "arquivo": hit["arquivo"], "pagina": hit["pagina"],
                                       "linha": hit["linha"], "valor": hit["valores"][0]["valor"]}, format="json")
    assert r.status_code == 200, r.json()
    job.refresh_from_db()
    assert job.selections["servidor.nascimento"]["pagina"] == 1 and job.selections["servidor.nascimento"]["valor"] == "1965-03-15"
    for item, q in (("vinculo.matricula", "matricula"), ("servidor.cpf", "cpf")):
        h = c.get(f"{base}/buscar/", {"q": q, "item": item}).json()["resultados"][0]
        assert h["valores"], (item, h)
        c.post(f"{base}/selecionar/", {"item": item, "arquivo": h["arquivo"], "pagina": h["pagina"], "linha": h["linha"],
                                       "valor": h["valores"][0]["valor"]}, format="json")
    assert job.__class__.objects.get(pk=job.pk).selections["servidor.cpf"]["valor"] == "52998224725"
    # salários: linha do desconto da ficha anual (÷ 14%) e linhas da folha antiga
    hits = c.get(f"{base}/buscar/", {"q": "previdencia", "item": "salarios"}).json()["resultados"]
    prev = next(h for h in hits if h["pagina"] == 1)
    prev_row = c.get(f"{base}/linha-tabela/", {"arquivo": prev["arquivo"], "pagina": 1, "linha": prev["linha"], "q": "previdencia"}).json()
    assert len(prev_row["meses"]) == 12 and prev_row["meses"][0] == {**prev_row["meses"][0], "competencia": "2025-01", "valor": "420.00"}
    r = c.post(f"{base}/salarios/", {"modo": "DESCONTO", "linhas": [{"arquivo": prev["arquivo"], "pagina": 1, "linha": prev["linha"], "busca": "previdencia"}]}, format="json")
    assert r.status_code == 200 and r.json()["meses_incluidos"] == 12
    grade = r.json()["grade"]
    assert grade["meses"] == 12 and grade["anos"][0]["meses"][0]["valor"] == "3000.00"
    old = [h for h in c.get(f"{base}/buscar/", {"q": "prev mun", "item": "salarios"}).json()["resultados"] if h["pagina"] == 2]
    r = c.post(f"{base}/salarios/", {"modo": "DESCONTO", "linhas": [{"arquivo": h["arquivo"], "pagina": 2, "linha": h["linha"], "busca": "prev mun"} for h in old]}, format="json").json()
    assert any("03/2025" in a["texto"] for a in r["grade"]["alertas"] if a["tipo"] == "repetido")  # mesmo mês nas duas fichas
    # SalContr: precisa do processo
    assert c.get(f"{base}/salcontr/", {"orgao": "45"}).status_code == 409
    job.refresh_from_db()
    job.selections = {**job.selections, "processo.numero": {"valor": "000123/2026"}}
    job.save(update_fields=["selections"])
    resp = c.get(f"{base}/salcontr/", {"orgao": "45"})
    assert resp.status_code == 200
    lines = resp.content.decode("latin-1").split("\r\n")[:-1]
    assert len(lines) == 12 and all(len(x) == 62 for x in lines)
    assert lines[0] == " 123  4512345     1000123/2026         0120251" + "3000.00".replace(".", "").rjust(16, "0")
    # retirar um dado
    c.post(f"{base}/limpar-dado/", {"item": "servidor.cpf"}, format="json")
    job.refresh_from_db()
    assert "servidor.cpf" not in job.selections


def test_so_salarios_automatico_e_imagem(institution, master, client_for):
    from apps.cadastros.models import Ente, Organ

    set_parameter(institution, "folha.aliquota_segurado", "0.14", date(2020, 1, 1))
    institution.sigfis_code = "123"
    institution.save(update_fields=["sigfis_code"])
    Organ.objects.create(institution=institution, ente=Ente.objects.create(institution=institution, name="Município"),
                         name="Prefeitura fictícia", sigfis_code="45")
    job = _job(institution)
    c = client_for(master)
    base = f"{URL}/{job.pk}"
    r = c.post(f"{base}/salarios/automatico/", {"substituir": True}, format="json")
    assert r.status_code == 200, r.json()
    d = r.json()
    grade = {f"{a['ano']}-{i + 1:02d}": m["valor"] for a in d["grade"]["anos"] for i, m in enumerate(a["meses"]) if m}
    assert len(grade) == 12 and grade["2025-01"] == "3000.00"  # desconto 420 ÷ 14%
    assert any("repetido" == a["tipo"] for a in d["grade"]["alertas"])  # março a maio também na folha antiga
    # arquivo só com o que foi lido nas fichas: matrícula e processo informados na hora
    resp = c.get(f"{base}/salcontr/", {"orgao": "45", "matricula": "777", "processo": "55/2026"})
    assert resp.status_code == 200 and resp.content.decode("latin-1").splitlines()[0][8:18] == "777       "
    # imagem da página com o trecho (recorte) e inteira
    f = job.files.get(file_name="ficha.pdf")
    import pymupdf

    pdf = pymupdf.open()
    pdf.new_page(width=595, height=842)
    pdf.new_page(width=595, height=842)
    f.file.save("ficha.pdf", ContentFile(pdf.tobytes()), save=True)
    img = c.get(f"{base}/arquivo/{f.pk}/pagina/1/", {"caixa": "200,120,240,128", "largura": "1000"})
    assert img.status_code == 200 and img["Content-Type"] == "image/png"
    full = c.get(f"{base}/arquivo/{f.pk}/pagina/1/", {"caixa": "200,120,240,128", "inteira": "1"})
    assert full.status_code == 200 and len(full.content) != len(img.content)


def test_digitar_quando_a_pagina_esta_ruim(institution, master, client_for):
    set_parameter(institution, "folha.aliquota_segurado", "0.14", date(2020, 1, 1))
    job = _job(institution)
    c = client_for(master)
    base = f"{URL}/{job.pk}"
    f = job.files.get(file_name="identidade.pdf")
    assert c.post(f"{base}/digitar/", {"item": "ato.data", "valor": "31/02/2025"}, format="json").status_code == 409
    r = c.post(f"{base}/digitar/", {"item": "ato.data", "valor": "15/06/2025", "arquivo": str(f.pk), "pagina": 1}, format="json")
    assert r.status_code == 200, r.json()
    c.post(f"{base}/digitar/", {"item": "proventos.valor", "valor": "4.321,09"}, format="json")
    c.post(f"{base}/digitar/", {"item": "acumulacao", "valor": "não"}, format="json")
    c.post(f"{base}/digitar/", {"item": "tempo.certidoes", "valor": "INSS 01/01/1990 a 31/12/1997 2922 dias"}, format="json")
    job.refresh_from_db()
    sel = job.selections
    assert sel["ato.data"]["valor"] == "2025-06-15" and sel["ato.data"]["digitado"] and sel["ato.data"]["pagina"] == 1
    assert sel["proventos.valor"]["valor"] == "4321.09" and sel["acumulacao"]["valor"] == "NAO"
    assert sel["tempo.certidoes"][0]["trecho"].startswith("INSS")
    # mês digitado na grade: substitui o lido; desconto vira base pela alíquota; vazio apaga
    g = c.post(f"{base}/salarios/mes/", {"competencia": "07/2025", "valor": "700,00", "modo": "DESCONTO"}, format="json").json()
    cell = next(m for a in g["anos"] for m in a["meses"] if m and m["competencia"] == "2025-07")
    assert cell["valor"] == "5000.00" and cell["fontes"][0]["digitado"]
    g = c.post(f"{base}/salarios/mes/", {"competencia": "07/2025", "valor": ""}, format="json").json()
    assert g["meses"] == 0


def test_arquivos_do_fatima_em_zip(institution, master, client_for):
    import io
    import zipfile

    set_parameter(institution, "folha.aliquota_segurado", "0.14", date(2020, 1, 1))
    institution.sigfis_code = "123"
    institution.save(update_fields=["sigfis_code"])
    job = _job(institution)
    c = client_for(master)
    base = f"{URL}/{job.pk}"
    assert c.get(f"{base}/arquivos-tce/", {"orgao": "45", "previa": 1}).status_code == 409  # sem matrícula/processo
    c.post(f"{base}/salarios/mes/", {"competencia": "01/2025", "valor": "3.000,00"}, format="json")
    c.post(f"{base}/digitar/", {"item": "ultima.rubricas", "valor": "001 VENCIMENTO 30 3.000,00"}, format="json")
    c.post(f"{base}/digitar/", {"item": "ultima.rubricas", "valor": "TOTAL PROVENTOS 3.000,00"}, format="json")
    c.post(f"{base}/digitar/", {"item": "proventos.rubricas", "valor": "MEDIA ARITMETICA 2.105,40"}, format="json")
    c.post(f"{base}/digitar/", {"item": "tempo.certidoes", "valor": "INSS empresa privada 01/01/1990 a 31/12/1997 2922 dias"}, format="json")
    c.post(f"{base}/digitar/", {"item": "servidor.nascimento", "valor": "15/03/1965"}, format="json")
    q = {"orgao": "45", "matricula": "12345", "processo": "1/2026"}
    prev = c.get(f"{base}/arquivos-tce/", {**q, "previa": 1}).json()
    assert prev["contagem"] == {"SalContr.txt": 1, "UltRemun.txt": 1, "Provento.txt": 1, "TempServAntes.txt": 1}, prev
    assert "15/03/1965" in prev["resumo"]
    r = c.get(f"{base}/arquivos-tce/", q)
    assert r.status_code == 200
    z = zipfile.ZipFile(io.BytesIO(r.content))
    assert {"SalContr.txt", "UltRemun.txt", "Provento.txt", "TempServAntes.txt", "Passo1_Informacoes_iniciais.txt", "LEIA-ME.txt"} <= set(z.namelist())
    ult = z.read("UltRemun.txt").decode("latin-1").split("\r\n")[0]
    assert len(ult) == 191 and ult[39:59].strip() == "VENCIMENTO" and ult.endswith("300000")
    tempo = z.read("TempServAntes.txt").decode("latin-1").split("\r\n")[0]
    assert tempo[39:55] == "0101199031121997" and tempo[55:57] == "01" and tempo[57:63].strip() == "2922"


def test_medidor_de_legibilidade(institution):
    def page(conf, n_chunks=10, ocr=True):
        return {"n": 1, "ocr": ocr, "linhas": [{"texto": "x", "chunks": [{"t": "a b", "b": [0, 0, 1, 1], "c": conf, "w": [[0, 1, "a"], [1, 2, "b"]]}
                                                                         for _ in range(n_chunks)]}]}

    assert busca.page_quality(page(90))[0] == "BOA"
    assert busca.page_quality(page(75))[0] == "MEDIA"
    assert busca.page_quality(page(40))[0] == "RUIM"
    assert busca.page_quality(page(95, n_chunks=3))[0] == "RUIM"  # quase nada legível na página
    assert busca.page_quality(page(10, ocr=False))[0] == "BOA"  # PDF digital
    job = _job(institution)  # páginas fictícias: ficha digitalizada (confiança 95) + identidade digital
    q = busca.quality(job)
    assert q["nivel"] == "BOA" and q["risco"] == "baixo" and len(q["arquivos"]) == 2
    f = job.files.get(file_name="ficha.pdf")
    pages = f.pages
    for ln in pages[0]["linhas"]:
        for c in ln["chunks"]:
            c["c"] = 40
    f.pages = pages
    f.save(update_fields=["pages"])
    job = ReadingJob.objects.get(pk=job.pk)  # cada requisição lê a remessa de novo (os arquivos ficam em memória só nela)
    q = busca.quality(job)
    assert q["nivel"] == "RUIM" and q["risco"] == "alto"
    ficha = next(a for a in q["arquivos"] if a["nome"] == "ficha.pdf")
    assert ficha["paginas_ruins"] == [1]


def test_concluir_e_reabrir_a_remessa(institution, master, client_for):
    job = _job(institution)
    c = client_for(master)
    base = f"{URL}/{job.pk}"
    r = c.post(f"{base}/concluir-remessa/", {}, format="json")
    assert r.status_code == 200 and r.json()["faltando"] > 0
    assert c.get(f"{base}/checklist/").json()["concluida"]["em"]
    assert c.get(f"{URL}/{job.pk}/").json()["remessa_concluida_em"]
    # concluída: não altera, mas continua lendo e gerando
    assert c.post(f"{base}/digitar/", {"item": "ato.numero", "valor": "1/2026"}, format="json").status_code == 409
    assert c.get(f"{base}/buscar/", {"q": "nome", "item": "servidor.nome"}).status_code == 200
    assert c.post(f"{base}/concluir-remessa/", {}, format="json").status_code == 409
    assert c.post(f"{base}/reabrir-remessa/", {"motivo": ""}, format="json").status_code == 409
    assert c.post(f"{base}/reabrir-remessa/", {"motivo": "Faltou a portaria"}, format="json").status_code == 200
    assert c.post(f"{base}/digitar/", {"item": "ato.numero", "valor": "1/2026"}, format="json").status_code == 200


def _sel(job, **vals):
    data = dict(job.selections or {})
    for k, v in vals.items():
        data[k] = v if isinstance(v, (list, dict)) and not isinstance(v, str) and k in ("salarios", "ultima.rubricas", "tempo.certidoes") else {"valor": v}
    job.selections = data
    job.save(update_fields=["selections"])


def test_planilha_de_proventos_pela_legislacao(institution, master, client_for):
    import io
    import zipfile

    from apps.leitura import planilha

    set_parameter(institution, "folha.aliquota_segurado", "0.14", date(1990, 1, 1))
    set_parameter(institution, "previdencia.inicio_rpps", "1991-04-26", date(1991, 4, 26))
    set_parameter(institution, "previdencia.vigencia_reforma_local", "2025-06-15", date(2025, 6, 15))
    institution.sigfis_code = "123"
    institution.save(update_fields=["sigfis_code"])
    job = _job(institution)
    # 10 salários fictícios de 1.000 a 10.000 (todos do RPPS)
    grid = {f"2015-{m:02d}": [{"valor": f"{m * 1000}.00", "arquivo": "x", "pagina": 1, "linha": m, "layout": "coluna"}] for m in range(1, 11)}
    _sel(job, salarios=grid, **{"servidor.sexo": "FEMININO", "servidor.nascimento": "1960-03-15", "vinculo.admissao": "1985-03-01",
                               "ato.vigencia": "2016-01-01", "processo.numero": "1/2016", "vinculo.matricula": "777",
                               "ultima.rubricas": [{"trecho": "001 VENCIMENTO 12.000,00"}, {"trecho": "002 ADICIONAL 500,00"}]})
    # antes da reforma: média dos 80% maiores = (3.000 + ... + 10.000) / 8 = 6.500
    r = planilha.calculate(job, 'art. 40, § 1º, III, "a", da CRFB/88 (redação EC 41/03) – voluntária integral')
    assert r["metodo"] == "MEDIA80" and r["competencias_media"] == 8 and r["media80"] == "6500.00" and r["valor"] == "6500.00"
    assert sum(1 for s in r["salarios"] if s["usado"]) == 8 and r["media100"] == "5500.00"
    # tempo: vínculo dividido na data de início do RPPS (antes = INSS Órgão de Origem)
    nat = [(p["natureza"], p["inicio"], p["fim"]) for p in r["periodos"]]
    assert nat == [("INSS_ORIGEM", "01/03/1985", "25/04/1991"), ("05", "26/04/1991", "31/12/2015")]
    # integralidade = última remuneração (soma das rubricas escolhidas)
    assert planilha.calculate(job, "art. 6º EC 41/03")["valor"] == "12500.00"
    # depois da reforma, 60% + 2% por ano acima de 20 anos (30 anos de contribuição = 80%) da média de 100%
    _sel(job, **{"ato.vigencia": "2026-01-01"})
    r = planilha.calculate(job, 'art. 2º, I, da Emenda à Lei Orgânica 28/25 c/c art. 10, § 1º, I, "a" e "b", da EC 103/19')
    assert r["tempo_anos"] == 40 and r["percentual"] == "100" and r["valor"] == "5500.00"
    # regra anterior à reforma com data-base depois dela: aviso de direito adquirido
    r = planilha.calculate(job, "art. 2º EC 41/03")
    assert any("direito adquirido" in a for a in r["avisos"])
    # usar na remessa: média, proventos e parcela única; arquivos com o tempo do órgão de origem e só os 80% maiores
    _sel(job, **{"ato.vigencia": "2016-01-01"})
    c = client_for(master)
    base = f"{URL}/{job.pk}"
    fund = 'art. 40, § 1º, III, "a", da CRFB/88 (redação EC 41/03) – voluntária integral'
    assert c.post(f"{base}/digitar/", {"item": "ato.fundamentacao_fatima", "valor": "qualquer coisa"}, format="json").status_code == 409
    assert c.post(f"{base}/digitar/", {"item": "ato.fundamentacao_fatima", "valor": fund}, format="json").status_code == 200
    resp = c.post(f"{base}/planilha-proventos/aplicar/", {"fundamentacao": fund}, format="json")
    assert resp.status_code == 200, resp.json()
    job.refresh_from_db()
    assert job.selections["calculo.media"]["valor"] == "6500.00" and job.selections["proventos.valor"]["valor"] == "6500.00"
    assert job.selections["proventos.rubricas"][0]["trecho"].startswith("PARCELA UNICA (MEDIA) 6.500,00")
    pdf = c.get(f"{base}/planilha-proventos/", {"formato": "pdf"})
    assert pdf.status_code == 200 and pdf.content[:4] == b"%PDF"
    z = zipfile.ZipFile(io.BytesIO(c.get(f"{base}/arquivos-tce/", {"orgao": "45"}).content))
    # TODOS os meses (100%), mesmo com média dos 80% maiores — conferido na importação real do FATIMA
    assert len(z.read("SalContr.txt").decode("latin-1").splitlines()) == 10
    leia = z.read("LEIA-ME.txt").decode("latin-1")
    assert "MÉDIA (R$ 6500.00)" in leia
    assert "matrícula 777 · órgão SIGFIS 45" in z.read("Passo1_Informacoes_iniciais.txt").decode("latin-1")
    apos = z.read("TempServApos.txt").decode("latin-1").splitlines()
    assert [ln[55:57] for ln in apos] == ["02", "05"]
    prov = z.read("Provento.txt").decode("latin-1").splitlines()[0]
    assert prov[39:59].strip() == "PARCELA UNICA (MEDIA" and prov.endswith("650000")
    assert prov[169:174] == "     " and prov[174:180] == "      "  # integral: sem fator nem percentual
    # pensão: o item do processo do TCE da inatividade passa a ser pedido
    c.post(f"{base}/digitar/", {"item": "processo.tipo", "valor": "Pensão de servidor civil"}, format="json")
    itens = [i["chave"] for p in c.get(f"{base}/checklist/").json()["passos"] for i in p["itens"]]
    assert "pensao.processo_tce" in itens


def test_sumario_do_processo_para_o_visualizador(institution, master, client_for):
    job = _job(institution)
    r = client_for(master).get(f"{URL}/{job.pk}/checklist/")
    assert r.status_code == 200, r.content
    arqs = {a["nome"]: a for a in r.json()["arquivos"]}
    assert arqs["ficha.pdf"]["paginas"] == 2
    assert arqs["ficha.pdf"]["documentos"] == [{"tipo": "FICHA_FINANCEIRA", "nome": "Ficha financeira", "de": 1, "ate": 2}]
