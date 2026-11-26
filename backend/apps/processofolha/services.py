"""Regras do processo de folha. Os valores vêm SEMPRE do motor existente (`folha.services`, `pessoal.services`)."""
import hashlib
import json
from collections import defaultdict
from datetime import date
from decimal import Decimal, InvalidOperation

from django.core.files.base import ContentFile
from django.db import transaction
from django.utils import timezone

from apps.audit.services import log_event
from apps.core.exceptions import BusinessRuleError
from apps.folha.models import Entry, PayrollRun, Rubric
from apps.pessoal.models import ActiveEntry, ActiveRubric, ActiveRun
from apps.protocolo import services as protocolo
from apps.protocolo.models import OPEN_STATUSES, Attachment, MovementKind, ProcessType

from .models import AttestKind, Attestation, CalcVersion, Category, Modality, PayrollProcess, ProcessRecord, RecordKind

MODULE = "ativos.processos_folha"
ZERO = Decimal("0")
DONE = ("FECHADA", "PAGA")
EDITABLE = ("ABERTA", "CALCULADA", "CONFERIDA")
SUPPLEMENT_REASONS = {
    "DIFERENCAS": "Diferenças remuneratórias", "NAO_PAGO": "Valores não pagos anteriormente", "REVISAO": "Revisão de benefício",
    "CORRECAO": "Correção de lançamentos", "RETROATIVO": "Valores retroativos", "DECISAO": "Decisão administrativa ou judicial",
    "OUTROS": "Outro pagamento justificado",
}
CHECK_ITEMS = [
    ("avisos", "Avisos do cálculo analisados"),
    ("movimentos", "Inclusões e exclusões de beneficiários conferidas"),
    ("variacao", "Variação em relação à competência anterior analisada"),
    ("rubricas", "Totais por rubrica conferidos"),
    ("encargos", "Bases de contribuição e IRRF conferidas"),
]
CHECK_SUPPLEMENT = ("fundamento", "Motivo, fundamento e documento da suplementar conferidos")
REQUIRED_DOCS = ["EMPENHO", "LIQUIDACAO", "ORDEM_PAGAMENTO", "COMPROVANTE_PAGAMENTO"]
SITUATIONS = [("ELABORACAO", "Em elaboração"), ("CALCULADA", "Calculada"), ("EM_CONFERENCIA", "Em conferência"),
              ("CONFERIDA", "Conferida"), ("APROVADA", "Aprovada"), ("FECHADA", "Fechada para pagamento"),
              ("INSTRUCAO", "Em instrução financeira"), ("PROCESSANDO", "Pagamento em processamento"),
              ("COMPROVADO", "Pagamento comprovado"), ("CONCLUIDA", "Concluída")]


def is_active(run) -> bool:
    return isinstance(run, ActiveRun)


def comp_of(run) -> tuple[int, int]:
    return (run.year, run.month) if is_active(run) else (run.competence.year, run.competence.month)


def run_label(run) -> str:
    seq = f" nº {run.sequence}" if run.kind == "SUPLEMENTAR" else ""
    return f"{run}{seq}"


# ------------------------------------------------------------------ leitura da folha (as duas, no mesmo formato)
def slips(run) -> list[dict]:
    out = []
    if is_active(run):
        rows = run.payslips.select_related("person").prefetch_related("items__rubric").order_by("person__name")
        for s in rows:
            out.append({"chave": str(s.link_id), "nome": s.person.name, "matricula": s.registration, "detalhe": s.position_name,
                        "bruto": s.gross, "descontos": s.discounts, "liquido": s.net, "base_prev": s.rpps_base, "base_ir": s.ir_base,
                        "patronal": s.employer_contribution, "banco": s.bank or {},
                        "itens": [{"codigo": i.code, "nome": i.name, "tipo": i.kind, "referencia": i.reference, "valor": i.amount,
                                   "calc": i.rubric.calc if i.rubric_id else ""} for i in s.items.all()]})
    else:
        rows = run.entries.select_related("beneficiary", "benefit").prefetch_related("items__rubric").order_by("beneficiary__name")
        for s in rows:
            out.append({"chave": str(s.benefit_id), "nome": s.beneficiary.name, "matricula": s.benefit.registration,
                        "detalhe": s.benefit.get_kind_display(), "bruto": s.gross, "descontos": s.discounts, "liquido": s.net,
                        "base_prev": s.rpps_base, "base_ir": s.ir_base, "patronal": ZERO, "banco": s.bank or {},
                        "itens": [{"codigo": i.code, "nome": i.name, "tipo": i.kind, "referencia": i.reference, "valor": i.amount,
                                   "calc": i.rubric.calc if i.rubric_id else ""} for i in s.items.all()]})
    return out


def _version_rows(run) -> list[dict]:
    return [{"chave": s["chave"], "nome": s["nome"], "matricula": s["matricula"], "bruto": str(s["bruto"]),
             "descontos": str(s["descontos"]), "liquido": str(s["liquido"]),
             "itens": sorted(f"{i['codigo']}|{i['referencia']}|{i['valor']}" for i in s["itens"])} for s in slips(run)]


def new_version(run) -> CalcVersion:
    rows = _version_rows(run)
    digest = hashlib.sha256(json.dumps(sorted(rows, key=lambda r: r["chave"]), sort_keys=True, ensure_ascii=False).encode()).hexdigest()
    field = {"active_run": run} if is_active(run) else {"payroll_run": run}
    n = CalcVersion.objects.filter(**field).count() + 1
    return CalcVersion.objects.create(institution=run.institution, run_label=run_label(run)[:200], number=n, values_hash=digest,
                                      totals=run.totals or {}, slips=rows, **field)


def current_version(run) -> CalcVersion | None:
    if not run:
        return None
    return run.versions.order_by("-number").first()


# ------------------------------------------------------------------ andamento e documentos no Protocolo
def note(pp: PayrollProcess, text: str):
    protocolo._move(pp.process, MovementKind.DESPACHO, text[:2000], from_sector=pp.process.current_sector)


def store_file(process, *, name: str, content: bytes, content_type: str, description: str) -> Attachment:
    sha = hashlib.sha256(content).hexdigest()
    att = Attachment(institution=process.institution, process=process, description=description[:255], file_name=name[:255],
                     file_size=len(content), content_type=content_type, sha256=sha)
    ext = "." + name.rsplit(".", 1)[-1].lower() if "." in name else ""
    att.file.save(f"{sha[:16]}{ext}", ContentFile(content), save=False)
    att.save()
    return att


def attach_statements(pp: PayrollProcess):
    """Ao fechar (ou vincular folha já fechada): os demonstrativos da versão fechada entram no processo, com hash."""
    from . import demonstrativos

    run = pp.run
    if run is None or pp.process.status not in OPEN_STATUSES:
        return
    v = current_version(run) or new_version(run)
    for kind, title in demonstrativos.KINDS.items():
        content = demonstrativos.build(pp, kind)
        store_file(pp.process, name=f"{kind}_v{v.number}.pdf", content=content, content_type="application/pdf",
                   description=f"{title} — versão {v.number} do cálculo")
    note(pp, f"Demonstrativos da versão {v.number} anexados automaticamente ({len(demonstrativos.KINDS)} PDFs).")


# ------------------------------------------------------------------ atestos
def attest(pp: PayrollProcess, kind: str, user, text: str = "") -> Attestation:
    v = current_version(pp.run) or new_version(pp.run)
    a = Attestation.objects.create(institution=pp.institution, process=pp, kind=kind, version_number=v.number,
                                   values_hash=v.values_hash, note=text, created_by=user)
    note(pp, f"{AttestKind(kind).label} atestada por {user.get_full_name() or user.username} (versão {v.number}).")
    return a


def invalidate(pp: PayrollProcess, reason: str, keep_conference: bool = False):
    qs = pp.attestations.filter(invalidated_at__isnull=True)
    if keep_conference:
        qs = qs.exclude(kind=AttestKind.CONFERENCIA)
    n = qs.update(invalidated_at=timezone.now(), invalidated_reason=reason[:255])
    if pp.approved_by_id:
        pp.approved_by, pp.approved_at, pp.approved_hash = None, None, ""
        pp.save(update_fields=["approved_by", "approved_at", "approved_hash", "updated_at"])
    if n:
        note(pp, f"{n} atesto(s) invalidado(s): {reason}")


def checklist_items(pp: PayrollProcess) -> list[tuple[str, str]]:
    return CHECK_ITEMS + ([CHECK_SUPPLEMENT] if pp.modality in (Modality.SUPLEMENTAR, Modality.DIFERENCAS) else [])


def require_conference_ready(pp: PayrollProcess):
    missing = [label for key, label in checklist_items(pp) if not (pp.checklist or {}).get(key)]
    if missing:
        raise BusinessRuleError(f"Complete o checklist da conferência no processo {pp.process.code}: " + "; ".join(missing) + ".")
    if pp.records.filter(kind=RecordKind.INCONSISTENCIA, active=True, resolved_at__isnull=True).exists():
        raise BusinessRuleError(f"Há inconsistência em aberto no processo {pp.process.code}.")


def require_approval(pp: PayrollProcess):
    v = current_version(pp.run)
    if not pp.approved_by_id or not v or pp.approved_hash != v.values_hash:
        raise BusinessRuleError(f"Esta folha está no processo {pp.process.code}: aprove-a lá antes de fechar para pagamento.")


@transaction.atomic
def set_check(pp: PayrollProcess, key: str, value: bool, user) -> PayrollProcess:
    if key not in dict(checklist_items(pp)):
        raise BusinessRuleError("Item de checklist inválido.")
    run = pp.run
    if run is None or run.status != "CALCULADA":
        raise BusinessRuleError("O checklist é preenchido com a folha calculada, antes de conferir.")
    data = dict(pp.checklist or {})
    if value:
        data[key] = {"por": user.get_full_name() or user.username, "em": timezone.now().isoformat()}
    else:
        data.pop(key, None)
    pp.checklist = data
    pp.conference_started_at = pp.conference_started_at or timezone.now()
    pp.save(update_fields=["checklist", "conference_started_at", "updated_at"])
    return pp


@transaction.atomic
def approve(pp: PayrollProcess, user, text: str = "") -> PayrollProcess:
    from apps.institutions.services import get_parameter

    run = pp.run
    if run is None or run.status != "CONFERIDA":
        raise BusinessRuleError("Só é possível aprovar uma folha conferida.")
    v = current_version(run) or new_version(run)
    if get_parameter(pp.institution, "folha.segregacao_processo", timezone.localdate(), default=False) and run.checked_by_id == user.pk:
        raise BusinessRuleError("Segregação de funções: quem conferiu a folha não pode aprová-la.")
    pp.approved_by, pp.approved_at, pp.approved_hash = user, timezone.now(), v.values_hash
    pp.save(update_fields=["approved_by", "approved_at", "approved_hash", "updated_at"])
    attest(pp, AttestKind.APROVACAO, user, text)
    log_event("UPDATE", module=MODULE, obj=pp, object_repr=f"{pp} — aprovação da folha", justification=text,
              extra={"versao": v.number, "hash": v.values_hash})
    return pp


# ------------------------------------------------------------------ abertura
def payroll_process_type(institution):
    """O tipo Folha de Pagamento do Protocolo (criado uma vez; pode ser renomeado e ter o prazo ajustado na Configuração)."""
    found = ProcessType.objects.filter(institution=institution, is_payroll=True).first()
    if found:
        return found
    t, _ = ProcessType.objects.get_or_create(institution=institution, name="Folha de Pagamento", defaults={
        "deadline_days": 60, "description": "Instrução do pagamento da folha: demonstrativos, conferência, empenho, liquidação, "
                                            "pagamento, recolhimentos e encerramento."})
    t.is_payroll = True
    t.save(update_fields=["is_payroll", "updated_at"])
    return t


def guard_protocol_close(process, archive: bool):
    """Concluir ou arquivar pelo Protocolo não pode pular a verificação de encerramento da folha."""
    pp = PayrollProcess.objects.filter(process=process).first()
    if pp is None or pp.concluded_at:
        return
    run = pp.run
    if archive and (run is None or run.status == "ABERTA"):
        return  # aberto por engano: sem cálculo, pode ser arquivado
    raise BusinessRuleError("Este processo é de folha de pagamento: encerre-o na aba Encerramento, que confere pagamento e documentos.")


def _protocol_process(request, sector, subject, existing=None, extra=None):
    if existing is not None:
        if existing.status not in OPEN_STATUSES:
            raise BusinessRuleError("O processo escolhido já está encerrado.")
        if PayrollProcess.objects.filter(process=existing).exists():
            raise BusinessRuleError(f"O processo {existing.code} já tem uma folha vinculada.")
        return existing
    if sector is None:
        raise BusinessRuleError("Escolha o setor que recebe o processo.")
    return protocolo.open_process(request, process_type=payroll_process_type(request.institution), sector=sector, subject=subject[:255],
                                  interested_name=request.institution.name[:150], **(extra or {}))


@transaction.atomic
def generate(request, *, category, modality, year, month, group=None, organ=None, sector=None, process=None, fund_source="", percent=None, extra=None):
    """Opção A: abre a folha pelo próprio motor (a mesma regra de abertura de sempre) e o processo dela."""
    from apps.folha import services as folha
    from apps.pessoal import services as pessoal

    inst = request.institution
    if modality in (Modality.SUPLEMENTAR, Modality.DIFERENCAS):
        raise BusinessRuleError("Use 'Abrir folha suplementar'.")
    if category == Category.ATIVOS:
        if organ is None:
            raise BusinessRuleError("Escolha o órgão.")
        run = pessoal.open_run(inst, organ=organ, year=year, month=month, kind=modality, percent=percent)
        where = organ.name
    elif category == Category.BENEFICIOS:
        if group is None:
            raise BusinessRuleError("Escolha a massa (fundo).")
        if modality == Modality.ADIANTAMENTO_13:
            raise BusinessRuleError("A folha de benefícios ainda não tem adiantamento de 13º; use a folha de 13º.")
        run = folha.open_run(inst, year=year, month=month, payroll_group=group, kind=modality)
        where = group.name
    else:
        raise BusinessRuleError("Categoria inválida.")
    subject = f"{Modality(modality).label} {month:02d}/{year} — {Category(category).label} — {where}"
    proc = _protocol_process(request, sector, subject, process, extra)
    return PayrollProcess.objects.create(institution=inst, process=proc, category=category, modality=modality, year=year, month=month,
                                         payroll_group=group, organ=organ, fund_source=fund_source,
                                         payroll_run=None if category == Category.ATIVOS else run,
                                         active_run=run if category == Category.ATIVOS else None)


@transaction.atomic
def link_existing(request, *, run, sector=None, process=None, fund_source="", extra=None):
    """Opção B: folha já processada entra no processo como está — nada é recalculado."""
    if run.processes.exists():
        raise BusinessRuleError("Esta folha já está vinculada a um processo.")
    active = is_active(run)
    year, month = comp_of(run)
    kind = run.kind
    if kind == "SUPLEMENTAR":
        kind = "DIFERENCAS" if (run.supplement or {}).get("finalidade") == "DIFERENCAS" else "SUPLEMENTAR"
    where = run.organ.name if active else run.payroll_group.name
    category = Category.ATIVOS if active else Category.BENEFICIOS
    subject = f"{Modality(kind).label} {month:02d}/{year} — {category.label} — {where}"
    proc = _protocol_process(request, sector, subject, process, extra)
    pp = PayrollProcess.objects.create(
        institution=request.institution, process=proc, category=category, modality=kind, year=year, month=month,
        payroll_group=None if active else run.payroll_group, organ=run.organ if active else None, fund_source=fund_source,
        payroll_run=None if active else run, active_run=run if active else None,
        parent=_parent_of(run))
    if run.status != "ABERTA" and current_version(run) is None:
        new_version(run)
    note(pp, f"Folha já processada vinculada ({run.get_status_display()}), sem recálculo.")
    if run.status in ("CONFERIDA", *DONE) and run.checked_by_id:
        attest(pp, AttestKind.CONFERENCIA, run.checked_by, "Conferência feita antes da vinculação ao processo.")
    if run.status in DONE:
        attach_statements(pp)
    return pp


def _parent_of(run):
    main = run.main_run
    return main.processes.first() if main else None


def _month_from(value, field: str) -> date:
    text = str(value or "").strip()
    try:
        if "/" in text:
            m, y = text.split("/")[:2]
            return date(int(y), int(m), 1)
        y, m = text.split("-")[:2]
        return date(int(y), int(m), 1)
    except (TypeError, ValueError):
        raise BusinessRuleError(f"{field}: informe o mês e o ano (MM/AAAA).")


@transaction.atomic
def open_supplement(request, *, category, year, month, reason, motive, basis, document, reference_start, reference_end,
                    group=None, organ=None, sector=None, process=None, fund_source="", main_process=None, extra=None, modality=None):
    """Folha suplementar com processo próprio (empenho e pagamento individualizados), ligada ao processo da principal."""
    from apps.folha import services as folha
    from apps.pessoal import services as pessoal

    if reason not in SUPPLEMENT_REASONS:
        raise BusinessRuleError("Escolha o tipo de suplementação.")
    if len((motive or "").strip()) < 10:
        raise BusinessRuleError("Descreva o motivo da suplementação (mínimo de 10 caracteres).")
    if not (basis or "").strip():
        raise BusinessRuleError("Informe a fundamentação administrativa ou legal.")
    if not (document or "").strip():
        raise BusinessRuleError("Informe o documento que fundamenta o pagamento.")
    r0, r1 = _month_from(reference_start, "Competência de referência inicial"), _month_from(reference_end, "Competência de referência final")
    if r0 > r1 or r1 > date(year, month, 1):
        raise BusinessRuleError("As competências de referência devem terminar até a competência de pagamento.")
    data = {"tipo": reason, "tipo_display": SUPPLEMENT_REASONS[reason], "motivo": motive.strip(), "fundamento": basis.strip(),
            "documento": document.strip(), "referencia_de": f"{r0:%m/%Y}", "referencia_ate": f"{r1:%m/%Y}",
            "finalidade": modality if modality in (Modality.SUPLEMENTAR, Modality.DIFERENCAS)
            else ("DIFERENCAS" if reason in ("DIFERENCAS", "RETROATIVO") else "SUPLEMENTAR")}
    inst = request.institution
    if category == Category.ATIVOS:
        if organ is None:
            raise BusinessRuleError("Escolha o órgão.")
        run = pessoal.open_supplementary(inst, organ=organ, year=year, month=month, data=data)
        where = organ.name
    else:
        if group is None:
            raise BusinessRuleError("Escolha a massa (fundo).")
        run = folha.open_supplementary(inst, year=year, month=month, payroll_group=group, data=data)
        where = group.name
    modality = Modality.DIFERENCAS if data["finalidade"] == "DIFERENCAS" else Modality.SUPLEMENTAR
    subject = f"Folha suplementar nº {run.sequence} {month:02d}/{year} — {Category(category).label} — {where}"
    proc = _protocol_process(request, sector, subject, process, extra)
    pp = PayrollProcess.objects.create(institution=inst, process=proc, category=category, modality=modality, year=year, month=month,
                                       payroll_group=group, organ=organ, fund_source=fund_source,
                                       payroll_run=None if category == Category.ATIVOS else run,
                                       active_run=run if category == Category.ATIVOS else None,
                                       parent=main_process or _parent_of(run))
    note(pp, f"Motivo: {motive.strip()} Fundamento: {basis.strip()} Documento: {document.strip()}")
    return pp


# ------------------------------------------------------------------ beneficiários e valores da suplementar
def _editable_supplement(pp: PayrollProcess):
    run = pp.run
    if run is None or run.kind != "SUPLEMENTAR":
        raise BusinessRuleError("Este processo não é de folha suplementar.")
    if run.status not in EDITABLE:
        raise BusinessRuleError("A suplementar está fechada: para alterar, reabra-a com justificativa.")
    return run


def _mark_stale(pp: PayrollProcess, run):
    """Mudou a relação de valores: o cálculo anterior deixa de valer e a folha precisa ser calculada de novo."""
    if run.status == "ABERTA":
        return
    (run.payslips if is_active(run) else run.entries).all().delete()
    run.status, run.totals, run.checked_by, run.checked_at = "ABERTA", {}, None, None
    run.save(update_fields=["status", "totals", "checked_by", "checked_at", "updated_at"])
    invalidate(pp, "Lançamentos da suplementar alterados.")
    pp.checklist, pp.conference_started_at = {}, None
    pp.save(update_fields=["checklist", "conference_started_at", "updated_at"])


def _money(value) -> Decimal:
    try:
        v = Decimal(str(value).replace(".", "").replace(",", ".") if "," in str(value) else str(value))
    except (InvalidOperation, TypeError):
        raise BusinessRuleError("Valor inválido.")
    if v <= 0:
        raise BusinessRuleError("O valor deve ser maior que zero.")
    return v.quantize(Decimal("0.01"))


@transaction.atomic
def add_line(pp: PayrollProcess, *, target_id, rubric_code, amount, reference, description="", duplicate_reason="") -> dict:
    run = _editable_supplement(pp)
    value = _money(amount)
    ref = _month_from(reference, "Competência de referência")
    year, month = comp_of(run)
    pay = date(year, month, 1)
    if ref > pay:
        raise BusinessRuleError("A competência de referência não pode ser posterior à de pagamento.")
    if is_active(run):
        from apps.employment.models import EmploymentLink

        link = EmploymentLink.objects.filter(institution=run.institution, organ=run.organ, pk=target_id).select_related("person").first()
        if link is None:
            raise BusinessRuleError("Escolha um servidor deste órgão.")
        rub = ActiveRubric.objects.filter(institution=run.institution, code=rubric_code, active=True, calc="LANCAMENTO").first()
        if rub is None:
            raise BusinessRuleError("Na suplementar, use rubrica de lançamento ativa.")
        other = ActiveEntry.objects.filter(link=link, rubric=rub, reference_competence=ref, active=True, supplement_run__isnull=False)
        who = link.person.name
    else:
        from apps.concessao.models import Benefit

        benefit = Benefit.objects.filter(institution=run.institution, payroll_group=run.payroll_group, pk=target_id).select_related("beneficiary").first()
        if benefit is None:
            raise BusinessRuleError("Escolha um beneficiário desta massa.")
        rub = (Rubric.objects.filter(institution=run.institution, code=rubric_code, active=True, calc="MANUAL").order_by("-version").first())
        if rub is None:
            raise BusinessRuleError("Na suplementar, use rubrica de lançamento (valor informado) ativa.")
        other = Entry.objects.filter(benefit=benefit, rubric_code=rub.code, reference_competence=ref, active=True, supplement_run__isnull=False)
        who = benefit.beneficiary.name
    if other.exists() and len((duplicate_reason or "").strip()) < 10:
        raise BusinessRuleError(f"{who} já tem a rubrica {rub.code} para {ref:%m/%Y} em folha suplementar. Para lançar de novo, "
                                "justifique (mínimo de 10 caracteres).")
    notes = (duplicate_reason or "").strip()
    if is_active(run):
        e = ActiveEntry.objects.create(institution=run.institution, link=link, rubric=rub, amount=value, start=pay, end=pay,
                                       process=pp.process, notes=notes, reference=(description or "")[:60],
                                       supplement_run=run, reference_competence=ref)
    else:
        e = Entry.objects.create(institution=run.institution, benefit=benefit, rubric_code=rub.code, description=(description or "")[:120],
                                 amount=value, start=pay, end=pay, process=pp.process, notes=notes, supplement_run=run,
                                 reference_competence=ref)
    log_event("CREATE", module=MODULE, obj=e, object_repr=f"Suplementar nº {run.sequence}: {who} — {rub.code} ref. {ref:%m/%Y} R$ {value}",
              justification=notes)
    _mark_stale(pp, run)
    return {"id": str(e.pk)}


@transaction.atomic
def remove_line(pp: PayrollProcess, entry_id, justification: str):
    run = _editable_supplement(pp)
    if len((justification or "").strip()) < 10:
        raise BusinessRuleError("Justifique a retirada (mínimo de 10 caracteres).")
    e = run.supplement_entries.filter(pk=entry_id, active=True).first()
    if e is None:
        raise BusinessRuleError("Lançamento não encontrado.")
    _mark_stale(pp, run)
    e.active = False
    e.notes = f"{e.notes} Retirado: {justification.strip()}".strip()
    e.save(update_fields=["active", "notes", "updated_at"])
    log_event("UPDATE", module=MODULE, obj=e, object_repr=f"Suplementar nº {run.sequence}: lançamento retirado", justification=justification.strip())


@transaction.atomic
def set_difference(pp: PayrollProcess, difference_id, include: bool):
    """Diferença apurada (decisão judicial, TCE, revisão): uma vez aqui, a folha mensal não paga de novo."""
    from apps.folha.models import Difference

    run = _editable_supplement(pp)
    if is_active(run):
        raise BusinessRuleError("Diferenças apuradas existem só para benefícios.")
    d = Difference.objects.filter(institution=run.institution, pk=difference_id, status="PENDENTE",
                                  benefit__payroll_group=run.payroll_group).first()
    if d is None:
        raise BusinessRuleError("Diferença não encontrada, já paga ou de outra massa.")
    if include and d.paid_run_id and d.paid_run_id != run.pk:
        raise BusinessRuleError("Esta diferença já está em outra folha: não pode ser paga em duplicidade.")
    if not include and d.paid_run_id != run.pk:
        raise BusinessRuleError("Esta diferença não está nesta suplementar.")
    Difference.objects.filter(pk=d.pk).update(paid_run=run if include else None)
    _mark_stale(pp, run)


def supplement_lines(pp: PayrollProcess) -> dict:
    run = pp.run
    if run is None or run.kind != "SUPLEMENTAR":
        return {"linhas": [], "diferencas": []}
    rows = []
    if is_active(run):
        for e in run.supplement_entries.filter(active=True).select_related("link__person", "rubric", "created_by"):
            rows.append({"id": str(e.pk), "beneficiario": e.link.person.name, "matricula": e.link.registration, "rubrica": e.rubric.code,
                         "rubrica_nome": e.rubric.name, "natureza": e.rubric.kind, "valor": str(e.amount or 0),
                         "referencia": f"{e.reference_competence:%m/%Y}" if e.reference_competence else "", "descricao": e.reference,
                         "lancado_por": e.created_by.get_full_name() if e.created_by_id else ""})
        diffs = []
    else:
        names = {r.code: r for r in Rubric.objects.filter(institution=run.institution, active=True).order_by("code", "version")}
        for e in run.supplement_entries.filter(active=True).select_related("benefit__beneficiary", "created_by"):
            r = names.get(e.rubric_code)
            rows.append({"id": str(e.pk), "beneficiario": e.benefit.beneficiary.name, "matricula": e.benefit.registration, "rubrica": e.rubric_code,
                         "rubrica_nome": r.name if r else "", "natureza": r.kind if r else "", "valor": str(e.amount or 0),
                         "referencia": f"{e.reference_competence:%m/%Y}" if e.reference_competence else "", "descricao": e.description,
                         "lancado_por": e.created_by.get_full_name() if e.created_by_id else ""})
        from apps.folha.models import Difference

        diffs = [{"id": str(d.pk), "beneficiario": d.benefit.beneficiary.name, "origem": d.get_origin_display(), "total": str(d.total),
                  "periodo": f"{d.start:%m/%Y} a {d.end:%m/%Y}", "nesta_folha": d.paid_run_id == run.pk, "processo": d.process.code if d.process_id else ""}
                 for d in Difference.objects.filter(institution=run.institution, status="PENDENTE", benefit__payroll_group=run.payroll_group)
                 .select_related("benefit__beneficiary", "process") if d.paid_run_id in (None, run.pk)]
    return {"linhas": rows, "diferencas": diffs}


# ------------------------------------------------------------------ registros externos
@transaction.atomic
def add_record(request, pp: PayrollProcess, *, kind, number="", when=None, amount=None, fund_source="", description="", upload=None) -> ProcessRecord:
    from apps.people.services import ALLOWED_CONTENT_TYPES, MAX_DOCUMENT_BYTES

    if kind not in RecordKind.values:
        raise BusinessRuleError("Tipo de registro inválido.")
    if pp.concluded_at:
        raise BusinessRuleError("Processo concluído não recebe novos registros.")
    if pp.process.status not in OPEN_STATUSES:
        raise BusinessRuleError("O processo está encerrado no Protocolo.")
    protocolo.require_sector_member(request, pp.process.current_sector)
    if kind in (RecordKind.INCONSISTENCIA, RecordKind.PARECER) and not (description or "").strip():
        raise BusinessRuleError("Descreva o apontamento.")
    if kind not in (RecordKind.INCONSISTENCIA, RecordKind.PARECER) and upload is None:
        raise BusinessRuleError("Anexe o documento (PDF, JPG ou PNG): o registro precisa de comprovação.")
    att = None
    if upload is not None:
        if upload.size > MAX_DOCUMENT_BYTES or getattr(upload, "content_type", "") not in ALLOWED_CONTENT_TYPES:
            raise BusinessRuleError("Envie PDF, JPG ou PNG de até 100 MB.")
        label = f"{RecordKind(kind).label}{' ' + number if number else ''}"
        att = store_file(pp.process, name=upload.name, content=upload.read(), content_type=upload.content_type, description=label)
    value = None
    if amount not in (None, ""):
        value = _money(amount)
    rec = ProcessRecord.objects.create(institution=pp.institution, process=pp, kind=kind, number=(number or "")[:60], date=when, amount=value,
                                       fund_source=(fund_source or pp.fund_source)[:120], description=description or "", attachment=att)
    note(pp, f"{RecordKind(kind).label} registrado{f' nº {number}' if number else ''}{f' — R$ {value}' if value else ''}.")
    log_event("CREATE", module=MODULE, obj=rec, object_repr=f"{pp} — {RecordKind(kind).label}", extra={"numero": number, "valor": str(value or "")})
    return rec


@transaction.atomic
def cancel_record(pp: PayrollProcess, record_id, justification: str):
    if pp.concluded_at:
        raise BusinessRuleError("Processo concluído não pode ser alterado.")
    if len((justification or "").strip()) < 10:
        raise BusinessRuleError("Justifique o cancelamento (mínimo de 10 caracteres).")
    r = pp.records.filter(pk=record_id, active=True).first()
    if r is None:
        raise BusinessRuleError("Registro não encontrado.")
    r.active, r.cancel_reason = False, justification.strip()
    r.save(update_fields=["active", "cancel_reason", "updated_at"])
    note(pp, f"{r.get_kind_display()} cancelado: {justification.strip()}")
    log_event("UPDATE", module=MODULE, obj=r, object_repr=f"{pp} — registro cancelado", justification=justification.strip())


@transaction.atomic
def resolve_record(pp: PayrollProcess, record_id, text: str):
    r = pp.records.filter(pk=record_id, active=True, kind=RecordKind.INCONSISTENCIA, resolved_at__isnull=True).first()
    if r is None:
        raise BusinessRuleError("Inconsistência não encontrada.")
    if len((text or "").strip()) < 5:
        raise BusinessRuleError("Diga como foi resolvida.")
    r.resolved_at = timezone.now()
    r.description = f"{r.description}\nResolvida: {text.strip()}"
    r.save(update_fields=["resolved_at", "description", "updated_at"])
    note(pp, f"Inconsistência resolvida: {text.strip()}")


# ------------------------------------------------------------------ pagamento
def payment(pp: PayrollProcess) -> dict:
    from apps.financeiro.models import ItemStatus, PaymentItem

    run = pp.run
    if run is None:
        return {"lotes": [], "rejeitados": [], "pendentes": 0, "pagos": 0, "por_retorno": 0, "comprovado": False}
    batches = list(run.payment_batches.exclude(status="CANCELADO").select_related("account"))
    items = PaymentItem.objects.filter(batch__in=batches)
    rejected = items.filter(status=ItemStatus.REJEITADO).select_related("beneficiary")
    # o líquido rejeitado pode ter sido reapresentado em outro lote e pago
    paid_people = set(items.filter(status=ItemStatus.PAGO).values_list("beneficiary_id", flat=True))
    open_rej = [i for i in rejected if i.beneficiary_id not in paid_people]
    by_return = items.filter(status=ItemStatus.PAGO).exclude(return_code="").count()
    proofs = pp.records.filter(kind=RecordKind.COMPROVANTE_PAGAMENTO, active=True, attachment__isnull=False)
    return {"lotes": [{"id": str(b.pk), "numero": b.number, "situacao": b.get_status_display(), "status": b.status, "total": str(b.total),
                       "itens": b.items_count, "data": b.payment_date.isoformat()} for b in batches],
            "rejeitados": [{"beneficiario": i.beneficiary.name, "valor": str(i.amount), "mensagem": i.return_message or i.return_code} for i in open_rej],
            "pendentes": items.filter(status__in=[ItemStatus.PENDENTE, ItemStatus.ENVIADO]).count(),
            "pagos": items.filter(status=ItemStatus.PAGO).count(), "por_retorno": by_return,
            "comprovado": run.status == "PAGA" and (by_return > 0 or proofs.exists()) and not open_rej}


@transaction.atomic
def external_payment(pp: PayrollProcess, when: date, user, text: str = "") -> PayrollProcess:
    """Pagamento feito fora do sistema (sem lote): só vale com comprovante anexado que feche com o líquido da folha."""
    from apps.folha import services as folha
    from apps.pessoal import services as pessoal

    run = pp.run
    if run is None or run.status != "FECHADA":
        raise BusinessRuleError("A folha precisa estar fechada.")
    if run.payment_batches.exclude(status="CANCELADO").exists():
        raise BusinessRuleError("A folha tem lote em Gestão Financeira › Pagamentos: o pagamento é confirmado por lá.")
    proofs = pp.records.filter(kind=RecordKind.COMPROVANTE_PAGAMENTO, active=True, attachment__isnull=False)
    paid = sum((r.amount or ZERO for r in proofs), ZERO)
    net = Decimal(str((run.totals or {}).get("liquido") or "0"))
    if paid != net:
        raise BusinessRuleError(f"Os comprovantes somam R$ {paid} e o líquido da folha é R$ {net}. Anexe os comprovantes do total pago.")
    (pessoal if is_active(run) else folha).mark_paid(run, when)
    log_event("UPDATE", module=MODULE, obj=pp, object_repr=f"{pp} — pagamento externo comprovado", justification=text)
    return pp


# ------------------------------------------------------------------ encargos
def _charges_group(item) -> str | None:
    calc = item["calc"]
    if calc in ("CONTRIB_RPPS", "CONTRIB_13", "CONTRIB_INSS"):
        return "PREVIDENCIA"
    if calc in ("IRRF", "IRRF_13", "IRRF_RRA"):
        return "IRRF"
    if calc in ("CONSIGNACAO", "PENSAO_ALIMENTICIA", "PENSAO_ALIMENTICIA_13") or (calc == "LANCAMENTO" and item["tipo"] == "DESCONTO"):
        return "CONSIGNACOES"
    return None


def charges(pp: PayrollProcess) -> list[dict]:
    run = pp.run
    total: dict = defaultdict(lambda: ZERO)
    patronal = ZERO
    if run is not None:
        for s in slips(run):
            patronal += s["patronal"]
            for it in s["itens"]:
                g = _charges_group(it)
                if g:
                    total[g] += it["valor"]
    rec = {"PREVIDENCIA": RecordKind.RECOLHIMENTO_PREVIDENCIA, "IRRF": RecordKind.RECOLHIMENTO_IRRF, "CONSIGNACOES": RecordKind.REPASSE_CONSIGNACAO}
    names = {"PREVIDENCIA": "Contribuição previdenciária retida", "IRRF": "IRRF retido", "CONSIGNACOES": "Consignações e outros descontos a repassar"}
    out = []
    for key, label in names.items():
        done = sum((r.amount or ZERO for r in pp.records.filter(kind=rec[key], active=True)), ZERO)
        out.append({"chave": key, "nome": label, "tipo_registro": rec[key].value, "apurado": str(total[key]), "registrado": str(done),
                    "diferenca": str(total[key] - done)})
    if patronal:
        out.append({"chave": "PATRONAL", "nome": "Contribuição patronal (informativa)", "tipo_registro": "", "apurado": str(patronal), "registrado": "", "diferenca": ""})
    return out


# ------------------------------------------------------------------ situação e encerramento
def situation(pp: PayrollProcess) -> tuple[str, str]:
    labels = dict(SITUATIONS)

    def pick(code):
        return code, labels[code]

    run = pp.run
    if pp.concluded_at:
        return pick("CONCLUIDA")
    if run is None or run.status == "ABERTA":
        return pick("ELABORACAO")
    if run.status == "CALCULADA":
        return pick("EM_CONFERENCIA" if pp.conference_started_at else "CALCULADA")
    if run.status == "CONFERIDA":
        v = current_version(run)
        return pick("APROVADA" if pp.approved_by_id and v and pp.approved_hash == v.values_hash else "CONFERIDA")
    pay = payment(pp)
    if pay["comprovado"]:
        return pick("COMPROVADO")
    if run.status == "PAGA" or any(b["status"] in ("APROVADO", "ARQUIVO_GERADO", "PROCESSADO") for b in pay["lotes"]):
        return pick("PROCESSANDO")
    if pp.records.filter(active=True, kind__in=[RecordKind.EMPENHO, RecordKind.LIQUIDACAO, RecordKind.AUTORIZACAO, RecordKind.ORDEM_PAGAMENTO]).exists():
        return pick("INSTRUCAO")
    return pick("FECHADA")


def closing_check(pp: PayrollProcess) -> list[dict]:
    from apps.institutions.services import get_parameter

    run = pp.run
    out = []

    def add(item, ok, detail="", blocks=True):
        out.append({"item": item, "ok": bool(ok), "detalhe": detail, "bloqueia": blocks})

    add("Folha gerada e fechada", run is not None and run.status in DONE, run.get_status_display() if run else "sem folha")
    pay = payment(pp)
    add("Pagamento comprovado (retorno do banco ou comprovante)", pay["comprovado"],
        "A remessa ao banco não comprova pagamento." if not pay["comprovado"] else f"{pay['pagos']} crédito(s) pago(s)")
    add("Nenhum crédito rejeitado em aberto", not pay["rejeitados"], f"{len(pay['rejeitados'])} rejeitado(s)" if pay["rejeitados"] else "")
    add("Nenhuma inconsistência em aberto", not pp.records.filter(kind=RecordKind.INCONSISTENCIA, active=True, resolved_at__isnull=True).exists())
    required = get_parameter(pp.institution, "folha.processo_documentos", timezone.localdate(), default=None) or REQUIRED_DOCS
    for kind in required:
        if kind not in RecordKind.values:
            continue
        n = pp.records.filter(kind=kind, active=True, attachment__isnull=False).count()
        add(f"Documento: {RecordKind(kind).label}", n > 0, f"{n} anexado(s)" if n else "não registrado")
    for c in charges(pp):
        if c["tipo_registro"] and Decimal(c["apurado"]) > 0:
            add(c["nome"], Decimal(c["diferenca"]) == 0, f"Apurado R$ {c['apurado']} × registrado R$ {c['registrado']}", blocks=False)
    return out


@transaction.atomic
def conclude(request, pp: PayrollProcess, text: str) -> PayrollProcess:
    from . import demonstrativos

    if pp.concluded_at:
        raise BusinessRuleError("O processo já foi concluído.")
    pending = [c["item"] for c in closing_check(pp) if c["bloqueia"] and not c["ok"]]
    if pending:
        raise BusinessRuleError("Falta para concluir: " + "; ".join(pending) + ".")
    if len((text or "").strip()) < 10:
        raise BusinessRuleError("Escreva o despacho final (mínimo de 10 caracteres).")
    store_file(pp.process, name="relatorio_final.pdf", content=demonstrativos.final_report(pp, request.user, text.strip()),
               content_type="application/pdf", description="Relatório final do processo de folha")
    pp.concluded_by, pp.concluded_at = request.user, timezone.now()
    pp.save(update_fields=["concluded_by", "concluded_at", "updated_at"])
    protocolo.close(request, pp.process, text.strip(), archive=False)
    log_event("CLOSE", module=MODULE, obj=pp, object_repr=str(pp), justification=text.strip())
    return pp
