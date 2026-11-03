"""Exclusão de um processo da Deliberação 260 lançado por engano ou em teste (tela Deliberação 260 › Processos).

Só para aposentadoria implantada a partir de PROCESSO DIGITALIZADO (Leitura inteligente): a concessão feita pelo
fluxo completo do SIST tem assinaturas e é desfeita por anulação, nunca apagada. Exige senha e motivo; recusa se o
benefício já entrou em alguma folha calculada ou se há registro de outro módulo ligado ao processo (eSocial,
COMPREV, financeiro...). Apaga a concessão com o que é só dela (trilha, parcelas, checklist, benefício sem folha) e o
processo do Protocolo criado pela implantação; desfaz a aposentadoria do vínculo. A pessoa, os documentos da pasta e
os PDFs da leitura ficam (a leitura vai para as antigas). Tudo registrado na auditoria (que não se apaga).
"""
from django.db import transaction
from django.db.models.deletion import Collector, ProtectedError

from apps.audit.services import log_event
from apps.core.exceptions import BusinessRuleError

from .models import Concession

# Só registros destes módulos podem ser apagados junto (os do próprio processo)
ALLOWED = {"concessao", "protocolo"}


def _delete(objs, removed: dict, depth=0):
    """Apaga levando junto o que aponta para eles com PROTECT — só dos módulos do processo."""
    objs = [o for o in objs if o.pk]
    if not objs:
        return
    if depth > 8:
        raise BusinessRuleError("O processo tem dependências demais para ser excluído automaticamente.")
    for _ in range(20):
        col = Collector(using="default")
        try:
            col.collect(objs)
        except ProtectedError as e:
            groups = {}
            for o in e.protected_objects:
                if o._meta.app_label not in ALLOWED:
                    raise BusinessRuleError(
                        f"Não é possível excluir: o processo já tem registro em outro módulo "
                        f"({o._meta.verbose_name}: {o}). Desfaça esse registro antes.") from None
                groups.setdefault(type(o), []).append(o)  # o Collector só aceita objetos do mesmo modelo
            for group in groups.values():
                _delete(group, removed, depth + 1)
            continue
        for model, items in col.data.items():
            if model._meta.app_label not in ALLOWED:
                raise BusinessRuleError(f"Não é possível excluir: há {model._meta.verbose_name_plural} ligados ao processo.")
            removed[str(model._meta.verbose_name_plural)] = removed.get(str(model._meta.verbose_name_plural), 0) + len(items)
        col.delete()
        return
    raise BusinessRuleError("Não foi possível excluir o processo.")


def _undo_retirement(c):
    """A implantação encerrou o vínculo como APOSENTADO e lançou o evento no histórico: volta a ATIVO."""
    from apps.employment.models import EventType, FunctionalEvent

    link = c.link
    if link is None or link.status != "APOSENTADO" or not (link.end_reason or "").startswith("Aposentadoria"):
        return False
    if Concession.objects.filter(link=link, kind="APOSENTADORIA").exclude(pk=c.pk).exists():
        return False
    FunctionalEvent.objects.filter(link=link, event_type=EventType.APOSENTADORIA, start_date=c.validity_date).delete()
    link.status, link.end_date, link.end_reason = "ATIVO", None, ""
    link.save(update_fields=["status", "end_date", "end_reason", "updated_at"])
    return True


def delete_concession(c, user, password: str, reason: str) -> dict:
    from apps.folha.models import PayrollEntry
    from apps.leitura.models import ReadingJob

    from .workflow import confirm_password

    reason = (reason or "").strip()
    if len(reason) < 5:
        raise BusinessRuleError("Informe o motivo da exclusão.")
    confirm_password(user, password)
    if c.analysis.get("origem") != "PROCESSO_DIGITALIZADO":
        raise BusinessRuleError("Só se exclui aposentadoria implantada a partir de processo digitalizado. "
                                "Concessão feita pelo fluxo do SIST é desfeita por anulação.")
    if PayrollEntry.objects.filter(benefit__concession=c).exists():
        raise BusinessRuleError("Não é possível excluir: o benefício já entrou em folha calculada. "
                                "Cesse o benefício em Concessão › Suspender, cessar ou reverter.")
    code, name, pk = c.process.code if c.process_id else "", c.person.name, str(c.pk)
    removed: dict = {}
    with transaction.atomic():
        jobs = [str(j) for j in ReadingJob.objects.filter(concession=c).values_list("pk", flat=True)]
        ReadingJob.objects.filter(concession=c).update(concession=None, archived=True)
        vinculo = _undo_retirement(c)
        proc = c.process
        _delete([c], removed)
        if proc is not None and not Concession.objects.filter(process=proc).exists():
            _delete([proc], removed)
        log_event("DELETE", module="concessao.implantacao", object_repr=f"Processo da Deliberação 260 excluído — {code} — {name}",
                  extra={"concessao": pk, "motivo": reason, "leituras_arquivadas": jobs, "removidos": removed,
                         "vinculo_reativado": vinculo})
    return {"processo": code, "removidos": removed, "vinculo_reativado": vinculo}


def delete_reading(job, user, reason: str = "") -> dict:
    """Leitura sem processo implantado: sai da lista (descartada e arquivada). Os PDFs continuam guardados."""
    from apps.leitura.models import JobStatus

    if job.concession_id:
        raise BusinessRuleError("Esta leitura já implantou um processo: exclua o processo na lista.")
    if job.status != JobStatus.APLICADO:
        job.status = JobStatus.DESCARTADO
    job.archived = True
    job.save(update_fields=["status", "archived", "updated_at"])
    log_event("UPDATE", module="concessao.leitura", obj=job, object_repr=f"Leitura excluída da lista — {job.title}",
              extra={"motivo": (reason or "").strip()})
    return {"ok": True}
