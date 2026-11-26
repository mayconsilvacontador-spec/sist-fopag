"""Pontos em que as duas folhas (benefícios e ativos) avisam o processo. Sem processo ligado, só guardam a versão do cálculo."""
from apps.core.exceptions import BusinessRuleError


def _pp(run):
    return run.processes.select_related("process").first()


def on_calculated(run):
    from . import services

    version = services.new_version(run)
    pp = _pp(run)
    if pp:
        services.invalidate(pp, f"Folha recalculada (versão {version.number}).")
        pp.checklist, pp.conference_started_at = {}, None
        pp.save(update_fields=["checklist", "conference_started_at", "updated_at"])
        services.note(pp, f"Folha calculada — versão {version.number}, hash {version.values_hash[:12]}, "
                          f"líquido R$ {version.totals.get('liquido', '0')}.")


def before_check(run):
    from . import services

    pp = _pp(run)
    if pp:
        services.require_conference_ready(pp)


def on_checked(run, user):
    from . import services

    pp = _pp(run)
    if pp:
        services.attest(pp, "CONFERENCIA", user)


def before_close(run):
    from . import services

    pp = _pp(run)
    if pp:
        services.require_approval(pp)


def on_closed(run, user):
    from . import services

    pp = _pp(run)
    if pp:
        services.attest(pp, "FECHAMENTO", user)
        services.attach_statements(pp)


def before_reopen(run):
    pp = _pp(run)
    if pp and pp.concluded_at:
        raise BusinessRuleError("O processo desta folha já foi concluído: a correção deve ser feita por folha suplementar.")


def on_reopened(run, justification):
    from . import services

    pp = _pp(run)
    if pp:
        services.invalidate(pp, "Folha reaberta.", keep_conference=True)
        services.note(pp, f"Folha reaberta: {justification}")


def on_paid(run):
    from . import services

    pp = _pp(run)
    if pp:
        services.note(pp, f"Pagamento registrado em {run.payment_date:%d/%m/%Y}.")


def before_delete(run):
    from . import services

    pp = _pp(run)
    if pp and pp.concluded_at:
        raise BusinessRuleError("O processo desta folha já foi concluído: a folha não pode ser excluída.")
    if pp:
        services.invalidate(pp, "Folha excluída.")
        services.note(pp, "Folha excluída; o processo fica aberto para gerar ou vincular outra.")
