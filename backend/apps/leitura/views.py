"""
Leitura inteligente de processos.
configuracao/            GET situação · POST {api_key?, model?, enabled?, privacy_ack?} (admin.configuracoes:editar)
configuracao/testar/     testa a chave com uma chamada mínima
leituras/                lista · POST multipart (titulo, arquivos[]) cria a leitura
leituras/<id>/           documentos lidos, campos, conferências e andamento
leituras/<id>/ler/       lê o próximo arquivo da fila (a tela chama até terminar)
leituras/<id>/campo/     {campo, valor?, confirmar?, ignorar?} · confirmar-alta/ · aplicar/ · descartar/
leituras/<id>/arquivo/<arquivo>/   PDF original (para conferir a página) · arquivo/<arquivo>/reler/
"""
from django.http import FileResponse, HttpResponse
from rest_framework import mixins, serializers, viewsets
from rest_framework.decorators import action
from rest_framework.exceptions import PermissionDenied
from rest_framework.parsers import FormParser, JSONParser, MultiPartParser
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.accounts.permissions import has_perm
from apps.audit.services import log_event
from apps.core.exceptions import BusinessRuleError
from apps.core.views import InstitutionScopedMixin

from . import reader, services
from .models import ENGINES, MODELS, JobStatus, ReadingJob

CONFIG_PERM = "admin.configuracoes:editar"


def _settings_data(s, can_config: bool):
    return {"motor": s.engine, "motores": [{"value": v, "label": lbl} for v, lbl in ENGINES],
            "pronto": s.engine == "LOCAL" or s.enabled, "ativo": s.enabled, "chave_cadastrada": bool(s.key_hint), "chave_final": s.key_hint, "modelo": s.model,
            "modelos": [{"value": v, "label": lbl} for v, lbl in MODELS], "ciencia_privacidade": s.privacy_ack,
            "ultimo_teste": s.last_test_at, "resultado_teste": s.last_test_result, "pode_configurar": can_config}


class SettingsView(InstitutionScopedMixin, APIView):
    module_code = "concessao.leitura"
    action_permissions = {"GET": "visualizar", "POST": "visualizar"}

    def get(self, request):
        s = services.settings_for(self.get_institution())
        return Response(_settings_data(s, has_perm(request, CONFIG_PERM)))

    def post(self, request):
        if not has_perm(request, CONFIG_PERM):
            raise PermissionDenied("Só quem configura o sistema pode alterar a leitura inteligente.")
        d = request.data

        def flag(k):
            return None if k not in d else str(d[k]).lower() in ("1", "true", "sim", "on")

        s = services.save_settings(self.get_institution(), api_key=d.get("api_key") or None,
                                   model=d.get("model") or None, enabled=flag("enabled"),
                                   privacy_ack=flag("privacy_ack"), engine=d.get("engine") or None)
        return Response(_settings_data(s, True))


class SettingsTestView(InstitutionScopedMixin, APIView):
    module_code = "concessao.leitura"
    action_permissions = {"POST": "visualizar"}

    def post(self, request):
        if not has_perm(request, CONFIG_PERM):
            raise PermissionDenied("Só quem configura o sistema pode testar a chave.")
        return Response({"resultado": services.test_settings(self.get_institution())})


class JobSerializer(serializers.ModelSerializer):
    status_display = serializers.CharField(source="get_status_display", read_only=True)
    created_by_name = serializers.CharField(source="created_by.full_name", read_only=True, default="")
    person_name = serializers.CharField(source="person.name", read_only=True, default="")
    andamento = serializers.SerializerMethodField()

    class Meta:
        model = ReadingJob
        fields = ["id", "title", "engine", "status", "status_display", "person", "person_name", "created_at",
                  "created_by_name", "applied_at", "andamento", "concession", "archived", "finalidade", "usa_folha",
                  "remessa_concluida_em", "mode", "preenchimento",
                  "arquivos_gerados_em", "servidor", "processo_numero"]

    finalidade = serializers.SerializerMethodField()
    usa_folha = serializers.BooleanField(source="institution.uses_benefit_payroll", read_only=True)

    def get_finalidade(self, o):
        return o.purpose or ("TCE_FOLHA" if o.institution.uses_benefit_payroll else "TCE")

    preenchimento = serializers.SerializerMethodField()

    servidor = serializers.SerializerMethodField()
    processo_numero = serializers.SerializerMethodField()

    def get_servidor(self, o):
        v = (o.selections or {}).get("servidor.nome")
        return (v.get("valor") if isinstance(v, dict) else "") or (o.person.name if o.person_id else "")

    def get_processo_numero(self, o):
        v = (o.selections or {}).get("processo.numero")
        return v.get("valor", "") if isinstance(v, dict) else ""

    def get_preenchimento(self, o):
        from .digitacao import fill_rate

        return fill_rate(o)

    def get_andamento(self, o):
        return services.progress(o)


class JobViewSet(InstitutionScopedMixin, mixins.ListModelMixin, mixins.RetrieveModelMixin, viewsets.GenericViewSet):
    module_code = "concessao.leitura"
    serializer_class = JobSerializer
    queryset = ReadingJob.objects.select_related("created_by", "person", "institution")
    parser_classes = [JSONParser, MultiPartParser, FormParser]
    action_permissions = {"create": "incluir", "ler": "incluir", "campo": "editar", "confirmar_alta": "editar", "confirmar_tudo": "editar",
                          "linha": "editar", "pagina": "visualizar",
                          "aplicar": "editar", "descartar": "editar", "arquivo": "visualizar", "reler": "incluir",
                          "juntar": "editar", "arquivos": "incluir", "pessoa": "editar", "implantacao": "visualizar",
                          "implantar": "editar", "limpar": "editar", "finalidade": "editar", "manual": "editar", "excluir": "editar",
                          "buscar": "visualizar", "checklist": "visualizar", "selecionar": "editar", "limpar_dado": "editar",
                          "linha_tabela": "visualizar", "salarios": "editar", "salarios_remover": "editar", "salcontr": "visualizar",
                          "salarios_automatico": "editar", "digitar": "editar", "regiao": "visualizar", "regiao_usar": "editar", "salario_mes": "editar", "arquivos_tce": "visualizar",
                          "concluir_remessa": "editar", "reabrir_remessa": "editar",
                          "planilha_proventos": "visualizar", "planilha_aplicar": "editar",
                          "pendencias": "visualizar", "salarios_planilha": "editar", "salarios_modelo": "visualizar",
                          "forma_trabalho": "visualizar"}

    def get_queryset(self):
        qs = super().get_queryset()
        if self.action == "list" and self.request.query_params.get("arquivadas") != "1":
            qs = qs.filter(archived=False)  # a lista mostra só as leituras não arquivadas (abrir pelo id continua valendo)
        return qs

    def create(self, request, *args, **kwargs):
        from . import digitacao

        if str(request.data.get("forma") or "").upper() == "DIGITACAO":  # remessa sem PDF, preenchida num formulário
            job = digitacao.create(self.get_institution(), request.data.get("titulo", ""), request.user)
            return Response(JobSerializer(job).data, status=201)
        digitacao.check_mode(self.get_institution(), "LEITOR")
        job = services.create_job(self.get_institution(), request.data.get("titulo", ""),
                                  request.FILES.getlist("arquivos"), request.user)
        return Response(JobSerializer(job).data, status=201)

    def retrieve(self, request, *args, **kwargs):
        job = self.get_object()
        files = [{"id": str(f.pk), "nome": f.file_name, "tamanho": f.file_size, "situacao": f.status,
                  "erro": f.error, "documentos": f.result.get("documentos", []), "lido_em": f.read_at,
                  "paginas": f.pages_total, "paginas_lidas": f.pages_done}
                 for f in job.files.all()]
        return Response({**JobSerializer(job).data, "arquivos": files, "conferencias": job.checks,
                         "aplicado": job.applied_summary, "tipos": reader.DOC_TYPES,
                         "deliberacao260": services.deliberacao260_coverage(job)})

    @action(detail=True, methods=["post"])
    def ler(self, request, pk=None):
        return Response(services.read_next(self.get_object(), request.user))

    @action(detail=True, methods=["post"])
    def campo(self, request, pk=None):
        d = request.data
        c = services.review_field(self.get_object(), str(d.get("campo", "")),
                                  value=d.get("valor") if "valor" in d else None,
                                  confirm=d.get("confirmar") if "confirmar" in d else None,
                                  ignore=d.get("ignorar") if "ignorar" in d else None)
        return Response(c)

    @action(detail=True, methods=["post"])
    def manual(self, request, pk=None):
        """Dado não localizado pela leitura: a equipe aponta a página e digita o valor (ou marca um documento)."""
        d = request.data
        try:
            page = int(d.get("pagina") or 0)
            end = int(d["pagina_final"]) if d.get("pagina_final") else None
        except (TypeError, ValueError):
            raise BusinessRuleError("Informe o número da página.")
        return Response(services.add_manual(self.get_object(), page=page, key=str(d.get("chave") or ""),
                                            value=str(d.get("valor") or ""), doc_type=str(d.get("tipo") or ""),
                                            page_end=end, file_id=str(d.get("arquivo") or ""),
                                            use=str(d.get("uso") or "")))

    @action(detail=True, methods=["post"])
    def linha(self, request, pk=None):
        d = request.data
        return Response(services.review_row(self.get_object(), str(d.get("documento", "")), int(d.get("indice", -1)),
                                            str(d.get("coluna", "")), d.get("valor")))

    @action(detail=True, methods=["get"], url_path=r"arquivo/(?P<file_id>[0-9a-f-]+)/pagina/(?P<page>\d+)")
    def pagina(self, request, pk=None, file_id=None, page=None):
        """Imagem da página com o dado destacado (?caixa=x0,y0,x1,y1, coordenadas do PDF)."""
        import pymupdf

        f = self._file(file_id)
        with f.file.open("rb") as fh:
            doc = pymupdf.open(stream=fh.read(), filetype="pdf")
        n = int(page) - 1
        if not 0 <= n < doc.page_count:
            raise BusinessRuleError("Página inexistente.")
        pg = doc[n]
        info = next((p for p in (f.pages or []) if p.get("n") == n + 1), None)
        turned = bool(info and info.get("rotacao") is not None)
        if turned:  # página lida depois de endireitada: a caixa está nas coordenadas da página em pé
            pg.set_rotation(info["rotacao"])
        qp = request.query_params
        try:
            box = [float(v) for v in qp.get("caixa", "").split(",")] if qp.get("caixa") else None
        except ValueError:
            box = None
        clip = None
        if box and len(box) == 4:
            shown = pymupdf.Rect(*box) if turned else pymupdf.Rect(*box) * pg.rotation_matrix  # coordenadas da imagem em pé
            unrot = (pymupdf.Rect(*box) * pg.derotation_matrix) if turned else pymupdf.Rect(*box)
            pad = max(3.0, pg.rect.width * 0.004)
            pg.draw_rect(unrot.normalize() + (-pad, -pad, pad, pad), color=(0.86, 0.15, 0.15), width=max(1.5, pg.rect.width * 0.0025))
            if not qp.get("inteira"):  # recorte em volta do dado: o trecho fica grande na tela
                shown.normalize()
                W, H = pg.rect.width, pg.rect.height
                mx = W if shown.width > W * 0.4 else W * 0.22
                my = H * float(qp.get("margem") or 0.1)
                clip = pymupdf.Rect(max(0, shown.x0 - mx), max(0, shown.y0 - my), min(W, shown.x1 + mx), min(H, shown.y1 + my))
        width = min(3200, max(600, int(qp.get("largura") or 1400)))
        zoom = width / (clip.width if clip else pg.rect.width)
        png = pg.get_pixmap(matrix=pymupdf.Matrix(zoom, zoom), clip=clip).tobytes("png")
        return HttpResponse(png, content_type="image/png")

    # ---------------------------------------------------------- remessa do TCE montada pela busca nos documentos
    @action(detail=True, methods=["get"])
    def buscar(self, request, pk=None):
        from . import busca

        return Response(busca.search(self.get_object(), request.query_params.get("q", ""), request.query_params.get("item")))

    @action(detail=True, methods=["get"])
    def checklist(self, request, pk=None):
        from . import busca

        job = self.get_object()
        return Response({**busca.checklist(job), "dados": job.selections or {}, "salarios": busca.salary_grid(job),
                         "arquivos": busca.files_index(job)})

    @action(detail=True, methods=["post"])
    def selecionar(self, request, pk=None):
        from . import busca

        d = request.data
        return Response(busca.select(self.get_object(), d.get("item"), file_id=d.get("arquivo"), page=d.get("pagina"),
                                     line=d.get("linha"), value=d.get("valor"), text=d.get("texto", ""), box=d.get("caixa"),
                                     user=request.user))

    @action(detail=True, methods=["post"], url_path="limpar-dado")
    def limpar_dado(self, request, pk=None):
        from . import busca

        idx = request.data.get("indice")
        return Response(busca.clear(self.get_object(), request.data.get("item"), int(idx) if idx not in (None, "") else None))

    @action(detail=True, methods=["get"], url_path="linha-tabela")
    def linha_tabela(self, request, pk=None):
        from . import busca

        p = request.query_params
        return Response(busca.table_row(self.get_object(), p.get("arquivo"), int(p.get("pagina", 0)), int(p.get("linha", 0)), p.get("q", "")))

    @action(detail=True, methods=["post"])
    def salarios(self, request, pk=None):
        from . import busca

        return Response(busca.add_salary_rows(self.get_object(), request.data.get("linhas") or [], request.data.get("modo"), request.user))

    @action(detail=True, methods=["get"], url_path="planilha-proventos")
    def planilha_proventos(self, request, pk=None):
        from . import planilha

        q = request.query_params
        if q.get("formato") == "pdf":
            resp = HttpResponse(planilha.pdf(self.get_object(), q.get("fundamentacao", "")), content_type="application/pdf")
            resp["Content-Disposition"] = 'attachment; filename="Planilha_de_proventos.pdf"'
            return resp
        return Response(planilha.calculate(self.get_object(), q.get("fundamentacao", "")))

    @action(detail=True, methods=["post"], url_path="planilha-proventos/aplicar")
    def planilha_aplicar(self, request, pk=None):
        from . import planilha

        return Response(planilha.apply(self.get_object(), request.data.get("fundamentacao", ""), request.user))

    # ---------------------------------------------------------- digitação e relatório do que falta
    @action(detail=False, methods=["get"], url_path="forma-trabalho")
    def forma_trabalho(self, request):
        from . import digitacao

        f = digitacao.forma_trabalho(self.get_institution())
        return Response({"forma": f, "descricao": digitacao.FORMAS[f]})

    @action(detail=True, methods=["get"])
    def pendencias(self, request, pk=None):
        from . import digitacao

        job = self.get_object()
        if request.query_params.get("formato") == "pdf":
            resp = HttpResponse(digitacao.pdf(job), content_type="application/pdf")
            resp["Content-Disposition"] = 'attachment; filename="Relatorio_do_que_falta.pdf"'
            return resp
        return Response(digitacao.pendencias(job))

    @action(detail=True, methods=["get"], url_path="salarios/modelo")
    def salarios_modelo(self, request, pk=None):
        from . import digitacao

        resp = HttpResponse(digitacao.salary_template(self.get_object()),
                            content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
        resp["Content-Disposition"] = 'attachment; filename="Planilha_de_salarios.xlsx"'
        return resp

    @action(detail=True, methods=["post"], url_path="salarios/planilha")
    def salarios_planilha(self, request, pk=None):
        from . import digitacao

        return Response(digitacao.import_salaries(self.get_object(), request.FILES.get("arquivo"), request.user))

    @action(detail=True, methods=["post"], url_path="concluir-remessa")
    def concluir_remessa(self, request, pk=None):
        from . import busca

        return Response(busca.conclude(self.get_object(), request.user))

    @action(detail=True, methods=["post"], url_path="reabrir-remessa")
    def reabrir_remessa(self, request, pk=None):
        from . import busca

        busca.reopen(self.get_object(), request.user, request.data.get("motivo", ""))
        return Response({"ok": True})

    @action(detail=True, methods=["get"], url_path="arquivos-tce")
    def arquivos_tce(self, request, pk=None):
        from . import busca

        q = request.query_params
        if q.get("previa"):
            d = busca.tce_files(self.get_object(), q.get("orgao", ""), q.get("matricula", ""), q.get("processo", ""))
            return Response({"contagem": d["contagem"], "avisos": d["avisos"], "resumo": d["resumo"],
                             "matricula": d["matricula"], "processo": d["processo"]})
        content, name = busca.tce_zip(self.get_object(), q.get("orgao", ""), q.get("matricula", ""), q.get("processo", ""))
        resp = HttpResponse(content, content_type="application/zip")
        resp["Content-Disposition"] = f'attachment; filename="{name}"'
        return resp

    @action(detail=True, methods=["post"])
    def digitar(self, request, pk=None):
        from . import busca

        d = request.data
        return Response(busca.type_value(self.get_object(), d.get("item"), d.get("valor", ""), file_id=d.get("arquivo") or "",
                                         page=d.get("pagina"), user=request.user))

    @action(detail=True, methods=["post"])
    def regiao(self, request, pk=None):
        """Lê a área que a pessoa selecionou na página (frações 0–1 da imagem mostrada)."""
        from . import regiao

        d = request.data
        return Response(regiao.read_region(self.get_object(), d.get("item") or "", file_id=d.get("arquivo") or "",
                                           page=int(d.get("pagina") or 0), frac=d.get("fracao") or []))

    @action(detail=True, methods=["post"], url_path="regiao/usar")
    def regiao_usar(self, request, pk=None):
        from . import regiao

        d = request.data
        return Response(regiao.use_region(self.get_object(), d.get("item") or "", file_id=d.get("arquivo") or "",
                                          page=int(d.get("pagina") or 0), box=d.get("caixa"), text=d.get("texto", ""),
                                          value=d.get("valor", ""), user=request.user))

    @action(detail=True, methods=["post"], url_path="salarios/mes")
    def salario_mes(self, request, pk=None):
        from . import busca

        d = request.data
        return Response(busca.set_salary(self.get_object(), d.get("competencia", ""), d.get("valor", ""), d.get("modo") or "BASE",
                                         request.user))

    @action(detail=True, methods=["post"], url_path="salarios/automatico")
    def salarios_automatico(self, request, pk=None):
        from . import busca

        return Response(busca.auto_salaries(self.get_object(), bool(request.data.get("substituir")), request.user))

    @action(detail=True, methods=["post"], url_path="salarios/remover")
    def salarios_remover(self, request, pk=None):
        from . import busca

        idx = request.data.get("indice")
        return Response(busca.remove_salary(self.get_object(), request.data.get("competencia"), int(idx) if idx not in (None, "") else None))

    @action(detail=True, methods=["get"])
    def salcontr(self, request, pk=None):
        from . import busca

        q = request.query_params
        text, name = busca.salcontr(self.get_object(), q.get("orgao", ""), user=request.user, matricula=q.get("matricula", ""),
                                    processo=q.get("processo", ""))
        resp = HttpResponse(text.encode("latin-1", "replace"), content_type="text/plain; charset=latin-1")
        resp["Content-Disposition"] = f'attachment; filename="{name}"'
        return resp

    @action(detail=True, methods=["post"], url_path="confirmar-tudo")
    def confirmar_tudo(self, request, pk=None):
        return Response(services.confirm_all(self.get_object(), request.user))

    @action(detail=True, methods=["post"], url_path="confirmar-alta")
    def confirmar_alta(self, request, pk=None):
        return Response({"confirmados": services.confirm_high(self.get_object())})

    @action(detail=True, methods=["post"])
    def aplicar(self, request, pk=None):
        from apps.cadastros.models import Organ

        inst, d = self.get_institution(), request.data
        organ = Organ.objects.filter(institution=inst, pk=d["orgao"]).first() if d.get("orgao") else None
        res = services.apply(self.get_object(), request.user, organ=organ, segment=d.get("massa") or "",
                             sex=d.get("sexo") or "", ctc_use=d.get("ctc") or {})
        return Response(res)

    @action(detail=True, methods=["post"])
    def descartar(self, request, pk=None):
        job = self.get_object()
        if job.status == JobStatus.APLICADO:
            raise BusinessRuleError("Leitura já aplicada ao cadastro não pode ser descartada.")
        job.status = JobStatus.DESCARTADO
        job.save(update_fields=["status", "updated_at"])
        log_event("UPDATE", module=services.MODULE, obj=job, object_repr=f"Leitura descartada — {job.title}")
        return Response(JobSerializer(job).data)

    @action(detail=True, methods=["post"])
    def excluir(self, request, pk=None):
        """Tira da lista uma leitura que não implantou processo (descartada e arquivada; os PDFs ficam guardados)."""
        from apps.concessao.exclusao import delete_reading

        return Response(delete_reading(self.get_object(), request.user, (request.data or {}).get("motivo", "")))

    @action(detail=True, methods=["post"])
    def finalidade(self, request, pk=None):
        """{finalidade: TCE_FOLHA | TCE} — o processo vai também para a folha ou só para a Deliberação 260."""
        job = self.get_object()
        value = str(request.data.get("finalidade") or "")
        if value not in ("TCE_FOLHA", "TCE", "FOLHA"):
            raise BusinessRuleError("Finalidade inválida.")
        if job.concession_id:
            raise BusinessRuleError("O benefício desta leitura já foi implantado: use 'Incluir na folha' na concessão.")
        if value in ("TCE_FOLHA", "FOLHA") and not job.institution.uses_benefit_payroll:
            raise BusinessRuleError("Esta instituição não usa a folha de benefícios do SIST (Administração › Instituição).")
        job.purpose = value
        job.save(update_fields=["purpose", "updated_at"])
        log_event("UPDATE", module=services.MODULE, obj=job, object_repr=f"Finalidade da leitura: {job.get_purpose_display()} — {job.title}")
        return Response(JobSerializer(job).data)

    @action(detail=False, methods=["post"])
    def limpar(self, request):
        """Limpa a lista para começar outro servidor: leituras em aberto viram DESCARTADO e todas ficam arquivadas.
        Nada é apagado (PDFs e dados continuam guardados; aparecem em ?arquivadas=1)."""
        qs = self.get_queryset().filter(archived=False)
        abertas = qs.filter(status__in=[JobStatus.LENDO, JobStatus.CONFERENCIA])
        n_desc = abertas.count()
        for job in abertas:
            log_event("UPDATE", module=services.MODULE, obj=job, object_repr=f"Leitura descartada (limpar lista) — {job.title}")
        abertas.update(status=JobStatus.DESCARTADO)
        n = qs.update(archived=True)
        log_event("UPDATE", module=services.MODULE,
                  object_repr=f"Lista de leituras limpa: {n} arquivada(s), {n_desc} descartada(s)")
        return Response({"arquivadas": n, "descartadas": n_desc})

    def _file(self, file_id):
        f = self.get_object().files.filter(pk=file_id).first()
        if f is None:
            raise BusinessRuleError("Arquivo não encontrado.")
        return f

    @action(detail=True, methods=["get"], url_path=r"arquivo/(?P<file_id>[0-9a-f-]+)")
    def arquivo(self, request, pk=None, file_id=None):
        f = self._file(file_id)
        resp = FileResponse(f.file.open("rb"), content_type="application/pdf")
        resp["Content-Disposition"] = "inline; filename=documento.pdf"
        return resp

    @action(detail=True, methods=["post"], url_path=r"arquivo/(?P<file_id>[0-9a-f-]+)/reler")
    def reler(self, request, pk=None, file_id=None):
        f = self._file(file_id)
        services.retry_file(f)
        return Response(services.progress(f.job))

    # ------------------------------------------------------------ processo digitalizado (implantacao.py)
    @action(detail=True, methods=["post"])
    def juntar(self, request, pk=None):
        """{leituras: [ids]} — leva os arquivos das outras leituras para esta."""
        from .implantacao import merge

        ids = request.data.get("leituras") or []
        sources = list(self.get_queryset().filter(pk__in=ids))
        job = merge(self.get_object(), sources, request.user)
        return Response(JobSerializer(job).data)

    @action(detail=True, methods=["post"])
    def arquivos(self, request, pk=None):
        from .implantacao import add_files

        job = add_files(self.get_object(), request.FILES.getlist("arquivos"))
        return Response(JobSerializer(job).data)

    @action(detail=True, methods=["post"])
    def pessoa(self, request, pk=None):
        """{pessoa: id | null} — escolhe a pessoa quando os documentos não trazem CPF."""
        from apps.people.models import Person

        from .implantacao import set_person

        pid = request.data.get("pessoa")
        person = Person.objects.filter(institution=self.get_institution(), pk=pid).first() if pid else None
        if pid and person is None:
            raise BusinessRuleError("Pessoa não encontrada.")
        return Response(JobSerializer(set_person(self.get_object(), person)).data)

    @action(detail=True, methods=["get"])
    def implantacao(self, request, pk=None):
        from .implantacao import prefill

        job = self.get_object()
        if not job.person_id:
            raise BusinessRuleError("Aplique a leitura à Pasta do Servidor primeiro.")
        return Response(prefill(job))

    @action(detail=True, methods=["post"])
    def implantar(self, request, pk=None):
        """Implanta na folha a aposentadoria já concedida (exige permissão de implantação e a senha)."""
        from apps.accounts.permissions import has_perm
        from apps.concessao.workflow import confirm_password

        from .implantacao import implant

        if not has_perm(request, "concessao.implantacao:aprovar"):
            raise PermissionDenied("Seu perfil não pode implantar benefícios na folha.")
        confirm_password(request.user, request.data.get("password", ""))
        return Response(implant(request, self.get_object(), request.data), status=201)


class RppsConfigView(InstitutionScopedMixin, APIView):
    """Configuração do RPPS para a Deliberação 260. GET situação; POST {secao, ...dados, motivo?} grava uma parte."""

    module_code = "concessao.rpps_config"
    action_permissions = {"GET": "visualizar", "POST": "editar"}

    def get(self, request):
        from . import rpps

        data = rpps.status(self.get_institution())
        data["pode_criar_rpps"] = bool(request.user.is_superuser)
        return Response(data)

    def post(self, request):
        from . import rpps

        data = dict(request.data)
        secao = str(data.pop("secao", "") or "")
        return Response(rpps.save(self.get_institution(), secao, data, request.user))


class RppsFactorsView(InstitutionScopedMixin, APIView):
    """POST multipart (table_month AAAA-MM, file CSV competencia;fator): tabela de fatores de correção do RPPS."""

    module_code = "concessao.rpps_config"
    parser_classes = [MultiPartParser, FormParser]
    action_permissions = {"POST": "editar"}

    def post(self, request):
        from datetime import date

        from apps.previdencia.services import import_factors

        raw = str(request.data.get("table_month") or "").strip()
        try:
            table = date.fromisoformat(raw + "-01" if len(raw) == 7 else raw)
        except ValueError:
            raise BusinessRuleError("Informe o mês da tabela (AAAA-MM).")
        upload = request.FILES.get("file")
        if upload is None:
            raise BusinessRuleError("Selecione o arquivo CSV (competencia;fator).")
        out = import_factors(self.get_institution(), table, upload.read())
        log_event("CREATE", module="concessao.rpps_config", obj=self.get_institution(),
                  object_repr=f"Fatores de correção da tabela {table:%m/%Y}")
        return Response(out)


class RppsCreateView(InstitutionScopedMixin, APIView):
    """POST {short_name, name, ente_name, city, uf, sigfis_code}: novo RPPS cliente (só o administrador geral)."""

    module_code = "concessao.rpps_config"
    action_permissions = {"POST": "editar"}

    def post(self, request):
        from . import rpps

        if not request.user.is_superuser:
            raise PermissionDenied("Só o administrador geral da instalação cadastra um RPPS novo.")
        inst = rpps.create_rpps(request.data, request.user)
        return Response({"id": str(inst.pk), "sigla": inst.short_name}, status=201)
