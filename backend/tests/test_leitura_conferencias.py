"""Conferências da leitura inteligente sem falsos positivos (processo inteiro, dados FICTÍCIOS):
CPF consolidado, nomes de terceiros, códigos ≠ matrícula, CTC (líquido × total para aposentadoria),
contracheques lidos por OCR, documento ausente e preparação para a Deliberação 260."""
from apps.leitura import services
from apps.leitura.models import FileStatus, JobStatus, ReadingFile, ReadingJob

from .test_fase5 import cpf

CPF_ = cpf(600000041)
OCR = "Lido por OCR local (folhas digitalizadas): confira os valores com a página. "


def _doc(tipo, campos, pag=1, ocr=True, **extra):
    return {"tipo": tipo, "titulo": tipo, "pagina_inicial": pag, "pagina_final": pag, "observacoes": OCR if ocr else "",
            "legibilidade": "regular" if ocr else "boa",
            "campos": [{"chave": k, "valor": v, "pagina": pag, "trecho": "", "confianca": "media", "caixa": None}
                       for k, v in campos], "frequencia": extra.get("frequencia", []), "rubricas": extra.get("rubricas", [])}


def _job(institution, docs):
    job = ReadingJob.objects.create(institution=institution, title="Processo fictício", status=JobStatus.CONFERENCIA)
    rf = ReadingFile.objects.create(institution=institution, job=job, file_name="processo.pdf", file_size=1, sha256="x",
                                    status=FileStatus.LIDO)
    rf.result = services._decorate(rf, {"documentos": docs})
    rf.save()
    return job


def _checks(job):
    return services.run_checks(job)


def test_processo_inteiro_sem_falsos_positivos(institution):
    nome = "SERVIDORA FICTICIA DE TESTE"
    docs = [
        _doc("REQUERIMENTO", [("pessoa.nome", nome), ("pessoa.cpf", CPF_), ("vinculo.matricula", "2056")], 2),
        _doc("DECLARACAO_ACUMULACAO", [("pessoa.nome", nome), ("pessoa.cpf", CPF_)], 3),
        _doc("RG_CPF", [("pessoa.nome", "SERVIDORA FICTICIA ALVES DE TESTE"), ("pessoa.cpf", CPF_)], 5),
        # portaria coletiva de férias: nome e matrícula de OUTRO servidor
        _doc("PORTARIA_OUTRA", [("pessoa.nome", "FULANO DE TAL OUTRO"), ("vinculo.matricula", "9999")], 13),
        _doc("HISTORICO_FUNCIONAL", [("pessoa.nome", nome), ("pessoa.cpf", CPF_), ("vinculo.matricula", "2056")], 19),
        # contracheque: "Funcionário: 1863" é código do sistema de folha
        _doc("CONTRACHEQUE", [("pessoa.nome", "100360 " + nome), ("pessoa.cpf", CPF_), ("vinculo.matricula", "1863"),
                              ("contracheque.total_proventos", "2087.52"), ("contracheque.total_descontos", "823.19"),
                              ("contracheque.liquido", "1264.33")], 24,
             rubricas=[{"natureza": "provento", "valor": "1546.31"}, {"natureza": "desconto", "valor": "5138.00"}]),
        # CTC: o líquido certificado é 7.135; a soma das linhas lidas pelo OCR deu 6.849
        _doc("CTC", [("pessoa.nome", nome), ("ctc.total_liquido_dias", "7135")], 30,
             frequencia=[{"periodo": "2005", "bruto": 365, "faltas": 0, "licencas": 0, "suspensoes": 0, "outras": 0,
                          "liquido": 365, "pagina": 30}, {"periodo": "2006", "bruto": 365, "faltas": 0, "licencas": 0,
                                                           "suspensoes": 0, "outras": 0, "liquido": 6484, "pagina": 30}]),
        _doc("DECISAO_TCE", [("pessoa.nome", "MARCELO FICTICIO RELATOR")], 44),
    ]
    checks = _checks(_job(institution, docs))
    by = {c["titulo"]: c for c in checks}
    erros = [c["titulo"] for c in checks if c["nivel"] == "erro"]
    assert erros == [], erros  # nada que bloqueie por leitura do OCR ou por terceiros

    # Teste 1 — CPF repetido: um campo consolidado com 5 evidências (CPF mascarado na tela)
    cpf_ok = next(c for c in checks if c["titulo"].startswith("CPF confirmado"))
    assert "em 5 documento(s)" in cpf_ok["titulo"] and len(cpf_ok["refs"]) == 5 and CPF_ not in cpf_ok["titulo"]
    # Teste 2 — nomes de terceiros (portaria coletiva, relator do TCE) e variação do nome não geram divergência
    assert not any("Nome diferente" in t for t in by) and any(t.startswith("Nome do servidor consistente") for t in by)
    # Teste 3 — código do sistema de folha (1863) × matrícula (2056): "a conferir", não erro; a portaria (9999) fica fora
    mat = next(c for c in checks if c["titulo"].startswith("Matrícula diferente"))
    assert mat["nivel"] == "aviso" and "9999" not in mat["detalhe"] and "código interno" in mat["detalhe"]
    # Teste 4 — CTC: diferença por OCR vira "conferir" (amarela)
    assert by["CTC: soma dos anos diferente do tempo líquido da certidão — conferir"]["nivel"] == "aviso"
    # Teste 5 — contracheque: rubricas mal lidas pelo OCR não bloqueiam; proventos − descontos = líquido confere
    assert by["Contracheque / demonstrativo de pagamento: proventos não somam o total — conferir"]["nivel"] == "aviso"
    assert not any("não dá o líquido" in t for t in by)

    # Teste 6 — documento ausente e preparação para a Deliberação 260 (sem inventar dados)
    cov = services.deliberacao260_coverage(ReadingJob.objects.get(title="Processo fictício"))
    situ = {i["campo"]: i["situacao"] for i in cov["itens"]}
    assert situ["CPF"] == "identificado" and situ["Nº do ato"] == "nao_localizado" and situ["CTC / mapa de tempo"] == "identificado"
    assert cov["total"] == cov["confirmados"] + cov["identificados"] + cov["nao_localizados"]


def test_divergencia_real_continua_erro(institution):
    """CPF diferente entre documentos do próprio servidor continua sendo erro (impede aplicar)."""
    docs = [_doc("REQUERIMENTO", [("pessoa.cpf", CPF_)], 1, ocr=False),
            _doc("RG_CPF", [("pessoa.cpf", cpf(600000042))], 2, ocr=False)]
    checks = _checks(_job(institution, docs))
    assert any(c["nivel"] == "erro" and c["titulo"].startswith("CPF diferente") for c in checks)


def test_aposentadoria_ignora_contracheque_da_atividade_e_terceiros(institution):
    """Processo de aposentadoria: contracheque de antes do ato (ativo) e nomes da portaria coletiva não confirmam nada."""
    nome = "SERVIDORA FICTICIA DE TESTE"
    docs = [
        _doc("REQUERIMENTO", [("pessoa.nome", nome), ("pessoa.cpf", CPF_), ("vinculo.matricula", "2056")], 2),
        _doc("HISTORICO_FUNCIONAL", [("pessoa.nome", nome), ("vinculo.matricula", "2056")], 19),
        _doc("CONTRACHEQUE", [("pessoa.nome", nome), ("vinculo.matricula", "1863"), ("contracheque.competencia", "2023-07"),
                              ("contracheque.situacao", "ativo"), ("contracheque.total_proventos", "2783.36")], 11),
        _doc("PORTARIA_OUTRA", [("pessoa.nome", "FULANA DE TAL TERCEIRA"), ("vinculo.matricula", "1187")], 13),
        _doc("ATO", [("pessoa.nome", nome), ("ato.data", "2023-11-06")], 40),
        _doc("CONTRACHEQUE", [("pessoa.nome", nome), ("contracheque.competencia", "2024-01"),
                              ("contracheque.situacao", "inativo"), ("contracheque.liquido", "1500.00")], 45),
    ]
    job = _job(institution, docs)
    assert services.scope_fields(job) > 0
    all_docs = [d for _, d in services.documents(job)]
    ativo, portaria, inativo = all_docs[2], all_docs[3], all_docs[5]
    assert ativo["uso"] == "atividade" and all(c["ignorado"] for c in ativo["campos"])
    assert all(c["ignorado"] and c["motivo"] for c in portaria["campos"])  # nome e matrícula de outra pessoa
    assert not any(c["ignorado"] for c in inativo["campos"])
    checks = services.run_checks(job)
    assert not any(c["titulo"].startswith("Matrícula diferente") for c in checks)  # 1863 (ativo) e 1187 (terceiro) fora
    assert any(c["titulo"].startswith("Matrícula confirmado") for c in checks)
    cov = {i["campo"]: i["situacao"] for i in services.deliberacao260_coverage(job)["itens"]}
    assert cov["Contracheque de aposentado/pensionista"] == "identificado"


def test_ctc_liquido_e_bruto_menos_faltas():
    """OCR leu o líquido igual ao bruto em ano com falta: vale a conta da certidão (7.144 − 9 = 7.135)."""
    from apps.leitura.ocr import normalize_ctc_rows

    rows = [{"periodo": str(2000 + i), "bruto": 365, "faltas": 0, "licencas": 0, "suspensoes": 0, "outras": 0,
             "liquido": 365, "pagina": 29} for i in range(19)] + \
           [{"periodo": "2019", "bruto": 209, "faltas": 0, "licencas": 0, "suspensoes": 0, "outras": 0, "liquido": 209, "pagina": 30}]
    rows[10]["faltas"], rows[12]["faltas"], rows[15]["faltas"] = 2, 6, 1
    normalize_ctc_rows(rows, 7135)
    assert sum(r["bruto"] for r in rows) == 7144 and sum(r["liquido"] for r in rows) == 7135
    assert rows[12]["liquido"] == 359 and not any(r.get("suspeito") for r in rows)  # a certidão confirma as linhas


def test_dado_nao_localizado_informado_pela_equipe(institution):
    nome = "SERVIDORA FICTICIA DE TESTE"
    job = _job(institution, [_doc("REQUERIMENTO", [("pessoa.nome", nome)], 2)])
    job.files.update(pages_total=40)
    c = services.add_manual(job, page=3, key="requerimento.data", value="10/05/2023")
    assert c["confirmado"] and c["manual"] and c["pagina"] == 3
    services.add_manual(job, page=20, page_end=22, doc_type="DECLARACAO_ACUMULACAO")
    cov = {i["campo"]: i["situacao"] for i in services.deliberacao260_coverage(job)["itens"]}
    assert cov["Data do requerimento"] == "confirmado" and cov["Declaração de acumulação"] == "identificado"


def _ctc_pdf(emissor: str, extra: str = ""):
    import pymupdf

    from apps.leitura import ocr

    d = pymupdf.open()
    pg = d.new_page(width=595, height=842)
    pg.insert_text((50, 60), "CERTIDAO DE TEMPO DE CONTRIBUICAO N 001/2026", fontsize=11)
    pg.insert_text((50, 90), f"Orgao expedidor: {emissor}", fontsize=10)
    if extra:
        pg.insert_text((50, 110), extra, fontsize=10)
    lines, _ = ocr.page_lines(pg)
    out = ocr.extract("CTC.pdf", [{"n": 1, "linhas": lines, "ocr": False}])
    return {c["chave"]: c["valor"] for c in out["documentos"][0]["campos"]}["ctc.regime_origem"]


def test_ctc_do_orgao_e_rpps_mesmo_citando_regime_geral():
    """A CTC emitida pelo próprio órgão é do RPPS; RGPS só quando quem emite é o INSS."""
    assert _ctc_pdf("PREFEITURA MUNICIPAL FICTICIA", "Averbado tempo do regime geral (INSS) de 1990 a 1995") == "RPPS"
    assert _ctc_pdf("INSTITUTO NACIONAL DO SEGURO SOCIAL - INSS") == "RGPS"


def test_acumulacao_declarada_explica_duas_matriculas(institution):
    """Declaração diz que acumula: duas matrículas = os dois cargos; conferidas pela equipe, o aviso some."""
    nome = "SERVIDORA FICTICIA DE TESTE"
    docs = [_doc("REQUERIMENTO", [("pessoa.nome", nome), ("vinculo.matricula", "6342")], 2),
            _doc("DECLARACAO_ACUMULACAO", [("pessoa.nome", nome), ("declaracao.acumula", "S")], 3),
            _doc("DECLARACAO_REGENCIA", [("pessoa.nome", nome), ("vinculo.matricula", "63421")], 5)]
    job = _job(institution, docs)
    titles = {c["titulo"]: c["nivel"] for c in services.run_checks(job)}
    assert titles["Matrículas diferentes — acumulação de cargos declarada"] == "aviso"
    hint = services.accumulation_hint(job, "6342")
    assert hint["acumula"] and hint["outras_matriculas"] == ["63421"] and hint["pagina"] == 3
    for rf in job.files.all():  # a equipe confere as duas matrículas
        for d in rf.result["documentos"]:
            for c in d["campos"]:
                c["confirmado"] = True
        rf.save()
    titles = {c["titulo"]: c["nivel"] for c in services.run_checks(job)}
    assert titles["Matrículas diferentes — acumulação de cargos declarada (conferido pela equipe)"] == "ok"
    assert not any(t.startswith("Matrícula diferente") for t in titles)


def test_marcar_contracheque_da_atividade_depois_de_aplicada(institution):
    """Documento do Anexo II que o leitor não achou: a equipe marca a página, mesmo com a leitura já aplicada."""
    from apps.leitura.models import JobStatus

    job = _job(institution, [_doc("REQUERIMENTO", [("pessoa.nome", "SERVIDORA FICTICIA DE TESTE")], 2)])
    job.files.update(pages_total=40)
    job.status = JobStatus.APLICADO
    job.save(update_fields=["status"])
    d = services.add_manual(job, page=12, doc_type="CONTRACHEQUE", use="atividade")
    assert d["uso"] == "atividade" and d["manual"] and d["pagina_inicial"] == 12
    try:  # digitar valor de dado só durante a conferência
        services.add_manual(job, page=3, key="requerimento.data", value="2025-01-01")
        raise AssertionError("deveria recusar")
    except Exception as e:
        assert "conferência" in str(e)
