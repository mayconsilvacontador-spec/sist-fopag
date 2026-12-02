"""Edição "SIST Deliberação 260": configuração do RPPS (alíquotas e peculiaridades) — dados FICTÍCIOS."""
from datetime import date

from apps.accounts.catalog import module_available
from apps.institutions.services import get_parameter, set_parameter
from apps.leitura import rpps

from .test_remessa_busca import URL, _job, ln

CFG = "/api/v1/deliberacao260/rpps/"


def test_configuracao_do_rpps_passo_a_passo(institution, master, client_for):
    c = client_for(master)
    d = c.get(CFG).json()
    assert d["pronto"] is False
    falta = {s["chave"]: s for s in d["secoes"]}
    assert "Código SIGFIS (unidade gestora)" in falta["dados"]["falta"] and falta["aliquotas"]["ok"] is False

    r = c.post(CFG, {"secao": "dados", "name": "Fundo Fictício de Previdência", "short_name": "FUNDOFIC",
                     "city": "Cidade Fictícia", "uf": "rj", "sigfis_code": "0123"}, format="json")
    assert r.status_code == 200, r.json()
    institution.refresh_from_db()
    assert institution.uf == "RJ" and institution.sigfis_code == "0123"

    r = c.post("/api/v1/arrecadacao/aliquotas/", {"tipo": "SERVIDOR", "percentual": "11", "inicio": "01/2000",
                                                  "fundamento": "Lei fictícia 1/1999"}, format="json")
    assert r.status_code in (200, 201), r.json()
    d = c.get(CFG).json()
    aliq = next(s for s in d["secoes"] if s["chave"] == "aliquotas")
    assert aliq["ok"] and "01/2000" in aliq["avisos"][0]  # alerta: falta alíquota de 07/1994 a 12/1999

    assert c.post(CFG, {"secao": "datas", "inicio_rpps": "1995-03-01"}, format="json").status_code == 409  # reforma não decidida
    r = c.post(CFG, {"secao": "datas", "inicio_rpps": "1995-03-01", "sem_reforma": True}, format="json")
    assert r.status_code == 200, r.json()
    assert get_parameter(institution, "previdencia.inicio_rpps") == "1995-03-01"
    assert get_parameter(institution, "previdencia.vigencia_reforma_local") == ""
    # mudar de ideia no mesmo dia atualiza (reforma com data própria)
    r = c.post(CFG, {"secao": "datas", "inicio_rpps": "1995-04-01", "reforma": "2024-01-01"}, format="json")
    assert r.status_code == 200, r.json()
    assert get_parameter(institution, "previdencia.inicio_rpps") == "1995-04-01"
    assert get_parameter(institution, "previdencia.vigencia_reforma_local") == "2024-01-01"

    c.post(CFG, {"secao": "federais"}, format="json")
    r = c.post(CFG, {"secao": "legislacao", "legislacao_local": "Lei Complementar fictícia nº 10/2024"}, format="json")
    assert r.json()["pronto"] is True
    assert c.post(CFG, {"secao": "natureza", "natureza_inss_origem": "2"}, format="json").status_code == 409
    c.post(CFG, {"secao": "natureza", "natureza_inss_origem": "01", "natureza_rpps_origem": "05"}, format="json")
    assert rpps.natureza(institution, "inss") == "01"

    # a legislação local aparece como sugestão no checklist da remessa
    job = _job(institution)
    items = [i for p in c.get(f"{URL}/{job.pk}/checklist/").json()["passos"] for i in p["itens"]]
    assert next(i for i in items if i["chave"] == "ato.legislacao_local")["sugestao"] == "Lei Complementar fictícia nº 10/2024"


def test_rubrica_propria_do_rpps_na_ficha(institution, master, client_for):
    """Ficha com nome de rubrica que o sistema não conhece ("IPREVFIC 11%"): só lê depois de cadastrada."""
    set_parameter(institution, "folha.aliquota_segurado", "0.11", date(2000, 1, 1))
    job = _job(institution)
    f = job.files.get(file_name="ficha.pdf")
    pages = f.pages
    pages[0]["linhas"][3] = ln(140, (60, "9 IPREVFIC 11%"), *[(x, "330,00") for x in [200 + 45 * i for i in range(12)]], (760, "3.960,00"))
    pages = [pages[0]]
    f.pages = pages
    f.save(update_fields=["pages"])
    c = client_for(master)
    r = c.post(f"{URL}/{job.pk}/salarios/automatico/", {"substituir": True}, format="json").json()
    assert r["meses_incluidos"] == 0
    c.post(CFG, {"secao": "ficha", "termos_desconto": "IPREVFIC"}, format="json")
    r = c.post(f"{URL}/{job.pk}/salarios/automatico/", {"substituir": True}, format="json").json()
    grade = {f"{a['ano']}-{i + 1:02d}": m["valor"] for a in r["grade"]["anos"] for i, m in enumerate(a["meses"]) if m}
    assert grade["2025-01"] == "3000.00"  # 330 ÷ 11%


def test_edicao_deliberacao260_so_mostra_a_remessa(settings, institution, master, client_for):
    settings.SIST_EDICAO = "DELIBERACAO260"
    assert module_available("concessao.leitura", "RPPS") and module_available("arrecadacao.aliquotas", "RPPS")
    assert not module_available("folha.painel", "RPPS") and not module_available("painel", "RPPS")
    me = client_for(master).get("/api/v1/auth/me/").json()
    assert me["edicao"] == "DELIBERACAO260"
    assert not any(p.startswith("folha.") for p in me["permissions"]) and "concessao.rpps_config:editar" in me["permissions"]
    assert client_for(master).get("/api/v1/folha/rubricas/").status_code == 403


def test_novo_rpps_so_pelo_administrador_geral(institution, master, client_for, django_user_model):
    c = client_for(master)
    assert c.post(f"{CFG}novo/", {"short_name": "NOVO", "name": "RPPS Novo"}, format="json").status_code == 403
    su = django_user_model.objects.create_superuser(username="geral", password="x" * 12, full_name="Administrador geral", must_change_password=False)
    r = client_for(su).post(f"{CFG}novo/", {"short_name": "novo", "name": "RPPS Novo Fictício", "city": "Outra", "uf": "RJ",
                                             "sigfis_code": "77"}, format="json", HTTP_X_INSTITUTION=str(institution.pk))
    assert r.status_code == 201, r.json()
    from apps.institutions.models import Institution

    novo = Institution.objects.get(short_name="NOVO")
    assert novo.kind == "RPPS" and get_parameter(novo, "salario_minimo", date(2010, 6, 1)) == "510.00"
