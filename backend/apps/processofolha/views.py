"""Processo de folha. Calcular, conferir e fechar continuam nos endpoints das folhas (mesmas permissões e mesmo motor)."""
from datetime import date

from django.db.models import Q
from django.http import HttpResponse
from rest_framework import mixins, serializers, viewsets
from rest_framework.decorators import action
from rest_framework.response import Response

from apps.core.views import InstitutionScopedMixin
from apps.concessao.workflow import confirm_password
from apps.core.exceptions import BusinessRuleError
from apps.folha.models import PayrollRun
from apps.institutions.models import PayrollGroup
from apps.pessoal.models import ActiveRun
from apps.protocolo.models import Sector
from apps.protocolo.services import process_for

from . import demonstrativos, services
from .models import Category, Modality, PayrollProcess, RecordKind


def _int(value, name):
    try:
        return int(value)
    except (TypeError, ValueError):
        raise serializers.ValidationError({name: "Informe um número."})


def _date(value):
    if not value:
        return None
    try:
        return date.fromisoformat(str(value)[:10])
    except ValueError:
        raise serializers.ValidationError("Data inválida.")


def _user(u):
    return (u.get_full_name() or u.username) if u else ""


def summary(pp: PayrollProcess) -> dict:
    run = pp.run
    code, label = services.situation(pp)
    t = (run.totals if run else {}) or {}
    return {"id": str(pp.pk), "processo": pp.process.code, "processo_id": str(pp.process_id), "categoria": pp.category,
            "categoria_display": pp.get_category_display(), "modalidade": pp.modality, "modalidade_display": pp.get_modality_display(),
            "ano": pp.year, "mes": pp.month, "competencia": f"{pp.month:02d}/{pp.year}",
            "onde": pp.organ.name if pp.organ_id else (pp.payroll_group.name if pp.payroll_group_id else ""),
            "onde_id": str(pp.organ_id or pp.payroll_group_id or ""),
            "fundo": pp.fund_source or (pp.payroll_group.get_segment_display() if pp.payroll_group_id else ""),
            "situacao": code, "situacao_display": label, "sequencia": run.sequence if run else None, "setor": pp.process.current_sector.name,
            "beneficiarios": t.get("beneficiarios", t.get("servidores", 0)), "proventos": t.get("proventos", "0"),
            "descontos": t.get("descontos", "0"), "liquido": t.get("liquido", "0")}


class PayrollProcessViewSet(InstitutionScopedMixin, mixins.ListModelMixin, mixins.RetrieveModelMixin, viewsets.GenericViewSet):
    module_code = services.MODULE
    queryset = PayrollProcess.objects.select_related("process__current_sector", "organ", "payroll_group", "payroll_run__competence",
                                                     "payroll_run__payroll_group", "active_run__organ", "approved_by", "concluded_by")
    serializer_class = serializers.Serializer
    action_permissions = {"create": "incluir", "suplementar": "incluir", "opcoes": "visualizar", "demonstrativo": "visualizar",
                          "linhas": "editar", "beneficiarios": "visualizar", "linha_remover": "editar", "diferenca": "editar", "checklist": "editar",
                          "aprovar": "aprovar", "registros": "editar", "registro_cancelar": "editar", "registro_resolver": "editar",
                          "pagamento_externo": "aprovar", "encerrar": "fechar"}

    def get_queryset(self):
        qs = super().get_queryset()
        p = self.request.query_params
        if p.get("ano"):
            qs = qs.filter(year=p["ano"])
        if p.get("categoria"):
            qs = qs.filter(category=p["categoria"])
        return qs

    def list(self, request, *args, **kwargs):
        rows = [summary(pp) for pp in self.get_queryset()[:300]]
        if request.query_params.get("situacao"):
            rows = [r for r in rows if r["situacao"] == request.query_params["situacao"]]
        return Response(rows)

    def retrieve(self, request, *args, **kwargs):
        pp = self.get_object()
        run = pp.run
        out = summary(pp)
        version = services.current_version(run)
        out["folha"] = None
        if run:
            out["folha"] = {"id": str(run.pk), "tipo": "ATIVOS" if services.is_active(run) else "BENEFICIOS", "status": run.status,
                            "status_display": run.get_status_display(), "kind": run.kind, "kind_display": run.get_kind_display(),
                            "rotulo": services.run_label(run), "avisos": run.warnings or [], "totais": run.totals or {},
                            "suplementar": run.supplement or {}, "conferida_por": _user(run.checked_by), "fechada_por": _user(run.closed_by)}
        out["versoes"] = [{"numero": v.number, "hash": v.values_hash, "em": v.created_at, "por": _user(v.created_by), "liquido": v.totals.get("liquido", "0"),
                           "beneficiarios": len(v.slips)} for v in (run.versions.select_related("created_by").order_by("-number") if run else [])]
        out["versao_atual"] = version.number if version else None
        out["atestos"] = [{"id": str(a.pk), "tipo": a.kind, "tipo_display": a.get_kind_display(), "versao": a.version_number, "por": _user(a.created_by),
                           "em": a.created_at, "observacao": a.note, "invalidado_em": a.invalidated_at, "motivo_invalidacao": a.invalidated_reason}
                          for a in pp.attestations.select_related("created_by")]
        out["aprovacao"] = {"por": _user(pp.approved_by), "em": pp.approved_at} if pp.approved_by_id else None
        out["checklist"] = [{"chave": k, "rotulo": label, "marcado": (pp.checklist or {}).get(k)} for k, label in services.checklist_items(pp)]
        out["registros"] = [{"id": str(r.pk), "tipo": r.kind, "tipo_display": r.get_kind_display(), "numero": r.number, "data": r.date, "valor": str(r.amount) if r.amount is not None else None,
                             "fundo": r.fund_source, "descricao": r.description, "anexo_id": str(r.attachment_id or ""), "anexo": r.attachment.file_name if r.attachment_id else "",
                             "sha256": r.attachment.sha256 if r.attachment_id else "", "por": _user(r.created_by), "em": r.created_at, "ativo": r.active,
                             "motivo_cancelamento": r.cancel_reason, "resolvida_em": r.resolved_at}
                            for r in pp.records.select_related("attachment", "created_by")]
        out["pagamento"] = services.payment(pp)
        out["encargos"] = services.charges(pp)
        out["encerramento"] = services.closing_check(pp)
        out["concluido"] = {"por": _user(pp.concluded_by), "em": pp.concluded_at} if pp.concluded_at else None
        out["demonstrativos"] = [{"tipo": k, "nome": v} for k, v in demonstrativos.KINDS.items()]
        out["movimentos"] = demonstrativos.movements(run) if run and run.status != "ABERTA" else None
        out["rubricas"] = [{"tipo": k[0], "codigo": k[1], "nome": k[2], "qtde": a["n"], "valor": str(a["v"])}
                           for k, a in demonstrativos._rubrics(services.slips(run))] if run else []
        out["anexos"] = [{"id": str(x.pk), "descricao": x.description, "arquivo": x.file_name, "sha256": x.sha256, "em": x.created_at} for x in pp.process.attachments.all()]
        out["andamentos"] = [{"tipo": m.get_kind_display(), "texto": m.text, "de": m.from_sector.name if m.from_sector_id else "", "para": m.to_sector.name if m.to_sector_id else "",
                              "em": m.occurred_at, "por": _user(m.created_by)} for m in pp.process.movements.select_related("from_sector", "to_sector", "created_by").order_by("-occurred_at")]
        out["principal"] = summary(pp.parent) if pp.parent_id else None
        out["suplementares"] = [summary(x) for x in pp.supplements.select_related("process__current_sector", "organ", "payroll_group", "payroll_run", "active_run")]
        out["linhas"] = services.supplement_lines(pp)
        out["pode_editar"] = not pp.concluded_at
        return Response(out)

    @action(detail=False, methods=["get"])
    def opcoes(self, request):
        from apps.cadastros.models import Organ
        from apps.folha.models import Rubric
        from apps.pessoal.models import ActiveRubric

        inst = self.get_institution()
        free_b = PayrollRun.objects.filter(institution=inst, processes__isnull=True).exclude(status="ABERTA").select_related("competence", "payroll_group")[:80]
        free_a = ActiveRun.objects.filter(institution=inst, processes__isnull=True).exclude(status="ABERTA").select_related("organ")[:80]
        return Response({
            "categorias": [{"valor": c.value, "nome": c.label} for c in Category],
            "modalidades": [{"valor": m.value, "nome": m.label} for m in Modality],
            "motivos": [{"valor": k, "nome": v} for k, v in services.SUPPLEMENT_REASONS.items()],
            "massas": [{"id": str(g.pk), "nome": g.name} for g in PayrollGroup.objects.filter(institution=inst, active=True)],
            "orgaos": [{"id": str(o.pk), "nome": o.name} for o in Organ.objects.filter(institution=inst).order_by("name")],
            "setores": [{"id": str(s.pk), "nome": s.name} for s in Sector.objects.filter(institution=inst, active=True).order_by("name")],
            "folhas_livres": [{"id": str(r.pk), "tipo": "BENEFICIOS", "nome": services.run_label(r), "situacao": r.get_status_display()} for r in free_b]
            + [{"id": str(r.pk), "tipo": "ATIVOS", "nome": services.run_label(r), "situacao": r.get_status_display()} for r in free_a],
            "rubricas_beneficios": [{"codigo": r.code, "nome": r.name, "tipo": r.kind} for r in Rubric.objects.filter(institution=inst, calc="MANUAL", active=True).order_by("code", "-version").distinct("code")],
            "rubricas_ativos": [{"codigo": r.code, "nome": r.name, "tipo": r.kind} for r in ActiveRubric.objects.filter(institution=inst, calc="LANCAMENTO", active=True).order_by("code")],
            "tipos_registro": [{"valor": k.value, "nome": k.label} for k in RecordKind],
        })

    def _common(self, d):
        from apps.cadastros.models import Organ

        inst = self.get_institution()
        group = PayrollGroup.objects.filter(institution=inst, pk=d.get("massa")).first() if d.get("massa") else None
        organ = Organ.objects.filter(institution=inst, pk=d.get("orgao")).first() if d.get("orgao") else None
        sector = Sector.objects.filter(institution=inst, pk=d.get("setor"), active=True).first() if d.get("setor") else None
        process = process_for(inst, d.get("processo")) if d.get("processo") else None
        extra = {"description": d.get("descricao") or "", "priority": d.get("prioridade") or "NORMAL",
                 "external_number": (d.get("numero_externo") or "")[:40]}
        return {"group": group, "organ": organ, "sector": sector, "process": process, "fund_source": (d.get("fundo") or "")[:120], "extra": extra}

    def create(self, request, *args, **kwargs):
        d, inst = request.data, self.get_institution()
        c = self._common(d)
        if d.get("folha"):  # B: vincular folha já gerada
            model = ActiveRun if d.get("folha_tipo") == "ATIVOS" else PayrollRun
            run = model.objects.filter(institution=inst, pk=d["folha"]).first()
            if run is None:
                raise BusinessRuleError("Folha não encontrada.")
            pp = services.link_existing(request, run=run, sector=c["sector"], process=c["process"], fund_source=c["fund_source"], extra=c["extra"])
        else:  # A: gerar nova folha pelo motor do sistema
            pp = services.generate(request, category=d.get("categoria"), modality=d.get("modalidade") or "MENSAL", year=_int(d.get("ano"), "ano"),
                                   month=_int(d.get("mes"), "mes"), percent=d.get("percentual"), **c)
        return Response({"id": str(pp.pk), "processo_id": str(pp.process_id), "processo": pp.process.code}, status=201)

    @action(detail=False, methods=["post"])
    def suplementar(self, request):
        d = request.data
        c = self._common(d)
        main = self.get_queryset().filter(pk=d["principal"]).first() if d.get("principal") else None
        pp = services.open_supplement(request, category=d.get("categoria"), year=_int(d.get("ano"), "ano"), month=_int(d.get("mes"), "mes"), reason=d.get("tipo"),
                                      motive=d.get("motivo"), basis=d.get("fundamento"), document=d.get("documento"), reference_start=d.get("referencia_de"),
                                      reference_end=d.get("referencia_ate"), main_process=main, modality=d.get("modalidade"), **c)
        return Response({"id": str(pp.pk), "processo_id": str(pp.process_id), "processo": pp.process.code}, status=201)

    @action(detail=True, methods=["get"])
    def beneficiarios(self, request, pk=None):
        """Quem pode entrar na suplementar: benefícios da massa ou vínculos do órgão (busca por nome ou matrícula)."""
        pp, term = self.get_object(), (request.query_params.get("q") or "").strip()
        if pp.active_run_id:
            from apps.employment.models import EmploymentLink

            qs = EmploymentLink.objects.filter(institution=pp.institution, organ=pp.organ).select_related("person")
            if term:
                qs = qs.filter(Q(person__name__icontains=term) | Q(registration__icontains=term))
            return Response([{"id": str(x.pk), "nome": x.person.name, "matricula": x.registration} for x in qs.order_by("person__name")[:30]])
        from apps.concessao.models import Benefit

        qs = Benefit.objects.filter(institution=pp.institution, payroll_group=pp.payroll_group).select_related("beneficiary")
        if term:
            qs = qs.filter(Q(beneficiary__name__icontains=term) | Q(registration__icontains=term))
        return Response([{"id": str(x.pk), "nome": x.beneficiary.name, "matricula": x.registration} for x in qs.order_by("beneficiary__name")[:30]])

    @action(detail=True, methods=["post"])
    def linhas(self, request, pk=None):
        d = request.data
        return Response(services.add_line(self.get_object(), target_id=d.get("beneficiario"), rubric_code=d.get("rubrica"), amount=d.get("valor"),
                                          reference=d.get("referencia"), description=d.get("descricao", ""), duplicate_reason=d.get("justificativa", "")), status=201)

    @action(detail=True, methods=["post"], url_path=r"linhas/(?P<linha>[^/.]+)/remover")
    def linha_remover(self, request, pk=None, linha=None):
        services.remove_line(self.get_object(), linha, request.data.get("justificativa", ""))
        return Response({"ok": True})

    @action(detail=True, methods=["post"])
    def diferenca(self, request, pk=None):
        services.set_difference(self.get_object(), request.data.get("diferenca"), bool(request.data.get("incluir")))
        return Response({"ok": True})

    @action(detail=True, methods=["post"])
    def checklist(self, request, pk=None):
        services.set_check(self.get_object(), request.data.get("chave"), bool(request.data.get("marcado")), request.user)
        return Response({"ok": True})

    @action(detail=True, methods=["post"])
    def aprovar(self, request, pk=None):
        confirm_password(request.user, request.data.get("password"))
        services.approve(self.get_object(), request.user, request.data.get("observacao", ""))
        return Response({"ok": True})

    @action(detail=True, methods=["post"])
    def registros(self, request, pk=None):
        d = request.data
        r = services.add_record(request, self.get_object(), kind=d.get("tipo"), number=d.get("numero", ""), when=_date(d.get("data")), amount=d.get("valor"),
                                fund_source=d.get("fundo", ""), description=d.get("descricao", ""), upload=request.FILES.get("file"))
        return Response({"id": str(r.pk)}, status=201)

    @action(detail=True, methods=["post"], url_path=r"registros/(?P<registro>[^/.]+)/cancelar")
    def registro_cancelar(self, request, pk=None, registro=None):
        services.cancel_record(self.get_object(), registro, request.data.get("justificativa", ""))
        return Response({"ok": True})

    @action(detail=True, methods=["post"], url_path=r"registros/(?P<registro>[^/.]+)/resolver")
    def registro_resolver(self, request, pk=None, registro=None):
        services.resolve_record(self.get_object(), registro, request.data.get("texto", ""))
        return Response({"ok": True})

    @action(detail=True, methods=["post"], url_path="pagamento-externo")
    def pagamento_externo(self, request, pk=None):
        confirm_password(request.user, request.data.get("password"))
        when = _date(request.data.get("data"))
        if when is None:
            raise BusinessRuleError("Informe a data do pagamento.")
        services.external_payment(self.get_object(), when, request.user, request.data.get("observacao", ""))
        return Response({"ok": True})

    @action(detail=True, methods=["post"])
    def encerrar(self, request, pk=None):
        confirm_password(request.user, request.data.get("password"))
        services.conclude(request, self.get_object(), request.data.get("despacho", ""))
        return Response({"ok": True})

    @action(detail=True, methods=["get"], url_path=r"demonstrativo/(?P<tipo>[a-z]+)")
    def demonstrativo(self, request, pk=None, tipo=None):
        pp = self.get_object()
        if pp.run is None or pp.run.status == "ABERTA":
            raise BusinessRuleError("Calcule a folha antes de emitir os demonstrativos.")
        content = demonstrativos.build(pp, tipo)
        resp = HttpResponse(content, content_type="application/pdf")
        resp["Content-Disposition"] = f'attachment; filename="{tipo}_{pp.process.number}_{pp.month:02d}_{pp.year}.pdf"'
        return resp
