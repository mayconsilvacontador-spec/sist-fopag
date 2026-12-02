"""Regras do memorial descritivo da Deliberação 260 (dados fictícios): fator de proporcionalidade no formato do FATIMA,
forma de admissão pela data de ingresso, data de validade = publicação e a remessa (busca) levada para a concessão."""
from datetime import date
from decimal import Decimal

from apps.concessao import del260
from apps.concessao.models import Parcel
from apps.leitura import rpps
from apps.leitura.busca import fatima_factor
from apps.leitura.models import ReadingJob
from apps.previdencia.models import ContributionSalary

from .test_deliberacao260_arquivos import _cenario


def _src(valor, **kw):
    return {"valor": valor, "arquivo": "", "arquivo_nome": "teste", "pagina": 1, "digitado": True, **kw}


def test_fator_de_proporcionalidade_do_fatima():
    # memorial: 1.925,55 ÷ 4.174,38 × 100 ≈ 46,12 — o arquivo do FATIMA tem 3 casas (nn,nnn)
    assert fatima_factor({"valor": "1925.55", "media_usada": "4174.38"}) == Decimal("46.128")
    assert fatima_factor({"valor": "4174.38", "media_usada": "4174.38"}) is None  # integral = vazio
    assert del260.fatima_pct(Decimal("0.461278")) == Decimal("46.128")
    assert del260.fatima_pct(Decimal("46.128")) == Decimal("46.128")
    assert del260.DEC3(Decimal("46.128"), 5) == "46128"


def test_provento_proporcional_no_arquivo(institution):
    c = _cenario(institution)
    c.integralidade = c.paridade = False
    c.save(update_fields=["integralidade", "paridade"])
    p = c.parcels.get(kind="PROVENTO")
    p.name, p.amount, p.proportionality = "Parcela Única (MÉDIA)", Decimal("1925.55"), Decimal(5051) / Decimal(10950)
    p.save()
    p.refresh_from_db()
    assert p.proportionality == Decimal("0.461279")
    line = del260.build(c)["arquivos"]["Provento.txt"].rstrip("\r\n")
    assert line[169:174] == "46128" and line.endswith("0000000000192555")


def test_forma_de_admissao_pela_data(institution, master):
    # sem configuração: concurso obrigatório desde a CF/88
    assert rpps.marco_concurso(institution) == date(1988, 10, 5)
    # com o início do RPPS = regime estatutário (Barra Mansa: Lei 2.379, de 26/04/1991)
    rpps.save(institution, "datas", {"inicio_rpps": "1991-04-26", "sem_reforma": True}, master)
    assert rpps.forma_admissao_sugerida(institution, "1991-04-25") == "Nomeação direta sem Concurso Público"
    assert rpps.forma_admissao_sugerida(institution, "1991-04-26") == "Concurso público"
    assert rpps.forma_admissao_sugerida(institution, "") == ""
    assert "05/10/1988" in rpps.aviso_forma_admissao(institution, "1990-03-01")  # depois da CF/88: conferir o ato
    assert rpps.aviso_forma_admissao(institution, "1985-03-01") == ""
    # parâmetro próprio prevalece; vazio volta ao início do RPPS
    rpps.save(institution, "datas", {"inicio_rpps": "1991-04-26", "sem_reforma": True, "marco_concurso": "1990-01-01"}, master)
    assert rpps.forma_admissao_sugerida(institution, "1990-06-01") == "Concurso público"
    rpps.save(institution, "datas", {"inicio_rpps": "1991-04-26", "sem_reforma": True, "marco_concurso": ""}, master)
    assert rpps.marco_concurso(institution) == date(1991, 4, 26)


def test_remessa_levada_para_a_concessao(institution, master):
    c = _cenario(institution)
    c.act_number, c.act_date, c.publication_date, c.publication_media = "", None, None, ""
    c.validity_date, c.validity_class, c.act_nature = None, None, ""
    c.save()
    c.parcels.filter(kind="REMUNERACAO").delete()
    ContributionSalary.objects.filter(person=c.person).delete()
    job = ReadingJob.objects.create(institution=institution, title="Remessa fictícia", status="CONFERENCIA", selections={
        "ato.numero": _src("123/2025"), "ato.data": _src("2025-07-01"), "ato.publicacao": _src("2025-07-03"),
        "ato.natureza": _src("Portaria"), "ato.meio_publicacao": _src("Boletim Oficial (fictício)"),
        "ato.classificacao_validade": _src("Data da publicação"),
        "vinculo.forma_admissao": _src("Nomeação direta sem Concurso Público"),
        "calculo.media": _src("4174.38"), "acumulacao": _src("NAO"), "proventos.refixacao": _src("NAO"),
        "ultima.competencia": _src("2025-06"),
        "ultima.rubricas": [{"trecho": "001 VENCIMENTO 3.000,00"}, {"trecho": "010 TRIENIO 15% 450,00"}],
        "salarios": {"2025-05": [{"valor": "5324.85", "arquivo": "a", "pagina": 1, "linha": 1}],
                     "2025-06": [{"valor": "5324.85", "arquivo": "a", "pagina": 1, "linha": 2}]},
    })
    done = del260.from_selections(c, job, master)
    c.refresh_from_db()
    assert c.act_number == "123/2025" and c.act_date == date(2025, 7, 1) and c.publication_date == date(2025, 7, 3)
    assert c.act_nature == "PORTARIA" and c.publication_media.startswith("Boletim")
    assert c.validity_date == date(2025, 7, 3) and c.validity_class == 1  # validade = publicação
    assert c.link.admission_form == 4
    assert c.del260_extra["media"] == "4174.38" and c.del260_extra["sem_acumulacao"] is True
    assert c.del260_extra["refixacao"] is False
    assert ContributionSalary.objects.filter(person=c.person).count() == 2
    rem = sorted(c.parcels.filter(kind="REMUNERACAO").values_list("name", "amount"))
    assert rem == [("TRIENIO", Decimal("450.00")), ("VENCIMENTO", Decimal("3000.00"))]
    assert any("Salários de contribuição: 2" in d for d in done)
    # nada é sobrescrito numa segunda vez
    assert not [d for d in del260.from_selections(c, job, master) if "Nº do ato" in d or "Salários" in d]
    assert Parcel.objects.filter(concession=c, kind="REMUNERACAO").count() == 2


def test_analise_da_concessao(institution, master, client_for):
    from apps.concessao import del260_review
    from apps.previdencia.rules import seed_rules

    seed_rules(institution, date(2025, 6, 15))
    c = _cenario(institution)  # fundamentação "Art. 6º da EC 41/2003", validade 01/01/2026, homem nascido em 1958
    an = del260_review.analysis(c)
    assert an["regra"]["codigo"] == "EC41_ART6" and an["origem_regra"] == "pela fundamentação do ato"
    assert an["data_apuracao"] == "2025-06-14"  # direito adquirido: apurado no último dia da regra antiga
    sit = {ln["chave"]: ln["situacao"] for ln in an["linhas"]}
    assert sit["idade"] == sit["contribuicao"] == sit["servico_publico"] == sit["carreira"] == sit["cargo"] == "Atendido"
    assert sit["ingresso"] == "Atendido" and sit["pedagio"] == "N/A" and sit["especial"] == "N/A"
    assert an["atendida"] is True
    r = del260_review.review(c)
    assert [p["titulo"] for p in r["passos"]][9:] == ["Análise da concessão", "Pendências"]
    assert r["passos"][9]["status"] == "ok"

    # regra escolhida pela equipe que o servidor não cumpre: vira alerta no passo 10
    cl = client_for(master)
    resp = cl.post(f"/api/v1/concessoes/{c.pk}/deliberacao260/passo/", {"regra_analise": "CF40_IIIA_PROF"}, format="json")
    assert resp.status_code in (200, 201), resp.content
    c.refresh_from_db()
    an = del260_review.analysis(c)
    assert an["regra"]["codigo"] == "CF40_IIIA_PROF" and an["origem_regra"] == "escolhida"
    assert {ln["chave"]: ln["situacao"] for ln in an["linhas"]}["especial"] == "Não atendido"  # sem magistério
    assert an["atendida"] is False
    assert del260_review.review(c)["passos"][9]["status"] == "alerta"


def test_portaria_fechada_media_x_integralidade(institution):
    from apps.concessao import del260_review

    c = _cenario(institution)  # integralidade, uma parcela "Proventos integrais"
    by = lambda: {k["campo"] for k in del260_review.review(c)["passos"][4]["criticas"] if k["nivel"] == "erro"}  # noqa: E731
    assert "Parcelas" in by()  # integralidade com parcela única = erro
    c.analysis = {**c.analysis, "origem": "PROCESSO_DIGITALIZADO"}
    c.save(update_fields=["analysis"])
    Parcel.objects.create(institution=institution, concession=c, kind="REMUNERACAO", name="Gratificação eventual",
                          amount=Decimal("100.00"), in_reference=False)
    assert del260.discriminate_integral(c) == 1  # só as parcelas que integram
    prov = list(c.parcels.filter(kind="PROVENTO").values_list("name", "amount"))
    assert prov == [("Remuneração de contribuição", Decimal("5048.54"))]
    assert "Parcelas" not in by()
    # parcela que não vai para a aposentadoria e sem fundamentação = alerta (análise jurídica), não erro
    crit3 = [k for k in del260_review.review(c)["passos"][2]["criticas"] if k["campo"] == "Gratificação eventual"]
    assert crit3 and all(k["nivel"] == "alerta" for k in crit3 if "jurídica" in k["mensagem"])
    # pela média não troca nada
    c.integralidade = False
    c.save(update_fields=["integralidade"])
    assert del260.discriminate_integral(c) == 0
