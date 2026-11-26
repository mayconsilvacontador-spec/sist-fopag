"""Exclusão pelo MASTER (senha + motivo), com prévia do que sai junto e bloqueio quando outro registro usa (FICTÍCIO)."""
from datetime import date

from apps.audit.models import AuditLog
from apps.cadastros.models import Ente, Organ, Position
from apps.employment.models import EmploymentLink
from apps.people.models import Person

from .conftest import PASSWORD

URL = "/api/v1/admin/exclusao/"


def test_master_exclui_orgao_com_senha(institution, master, consulta, client_for):
    ente = Ente.objects.create(institution=institution, name="Município Fictício")
    livre = Organ.objects.create(institution=institution, ente=ente, name="Órgão de teste sem uso")
    usado = Organ.objects.create(institution=institution, ente=ente, name="Órgão com servidor")
    p = Person.objects.create(institution=institution, cpf="52998224725", name="Servidor Fictício",
                              birth_date=date(1980, 1, 1), sex=2)
    EmploymentLink.objects.create(institution=institution, person=p, organ=usado,
                                  position=Position.objects.create(institution=institution, name="CARGO"),
                                  registration="1", public_service_start=date(2020, 1, 1), ente_start=date(2020, 1, 1),
                                  position_start=date(2020, 1, 1))
    c = client_for(master)
    body = {"endpoint": "organs", "id": str(livre.pk)}
    assert client_for(consulta).post(URL, body, format="json").status_code in (403, 409)
    prev = c.post(URL, body, format="json")
    assert prev.status_code == 200, prev.json()
    assert prev.json()["pode_excluir"] and Organ.objects.filter(pk=livre.pk).exists()  # prévia não apaga
    # vínculo usando o órgão: recusa e mostra quem usa
    blk = c.post(URL, {"endpoint": "organs", "id": str(usado.pk)}, format="json").json()
    assert not blk["pode_excluir"] and blk["bloqueios"]
    assert c.post(URL, {"endpoint": "organs", "id": str(usado.pk), "confirmar": True, "password": PASSWORD,
                        "motivo": "Teste de exclusão bloqueada"}, format="json").status_code == 409
    # senha errada e motivo curto
    assert c.post(URL, {**body, "confirmar": True, "password": "errada", "motivo": "Cadastrado por engano"},
                  format="json").status_code == 409
    assert c.post(URL, {**body, "confirmar": True, "password": PASSWORD, "motivo": "curto"}, format="json").status_code == 409
    r = c.post(URL, {**body, "confirmar": True, "password": PASSWORD, "motivo": "Cadastrado por engano no teste"},
               format="json")
    assert r.status_code == 200, r.json()
    assert not Organ.objects.filter(pk=livre.pk).exists()
    log = AuditLog.objects.filter(module="admin.exclusao").latest("timestamp")
    assert log.extra["dados"]["name"] == "Órgão de teste sem uso" and log.justification == "Cadastrado por engano no teste"
    # nunca a auditoria nem usuários
    assert c.post(URL, {"endpoint": "users", "id": str(master.pk)}, format="json").status_code == 409
