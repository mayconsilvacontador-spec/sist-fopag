"""Limpar a lista de leituras: em conferência → descartada; todas arquivadas; nada apagado."""
from apps.leitura.models import ReadingJob

URL = "/api/v1/leitura/leituras"


def test_limpar_lista(institution, master, consulta, client_for):
    mk = lambda t, s: ReadingJob.objects.create(institution=institution, title=t, status=s)  # noqa: E731
    conf, apl, desc = mk("Servidor A", "CONFERENCIA"), mk("Servidor B", "APLICADO"), mk("Servidor C", "DESCARTADO")
    c = client_for(master)
    assert len(c.get(f"{URL}/").json()["results"]) == 3
    assert client_for(consulta).post(f"{URL}/limpar/").status_code == 403
    r = c.post(f"{URL}/limpar/").json()
    assert r == {"arquivadas": 3, "descartadas": 1}
    assert c.get(f"{URL}/").json()["results"] == []
    antigas = c.get(f"{URL}/?arquivadas=1").json()["results"]
    assert {j["title"] for j in antigas} == {"Servidor A", "Servidor B", "Servidor C"} and all(j["archived"] for j in antigas)
    conf.refresh_from_db(); apl.refresh_from_db()
    assert conf.status == "DESCARTADO" and apl.status == "APLICADO"  # aplicada continua aplicada
    assert c.get(f"{URL}/{conf.pk}/").status_code == 200  # abrir pelo id continua possível
    assert ReadingJob.objects.filter(institution=institution).count() == 3  # nada apagado
