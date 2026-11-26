"""Fila de leitura, conferências automáticas entre documentos e aplicação dos dados conferidos ao cadastro."""
import hashlib
import re
import unicodedata
from datetime import date
from decimal import Decimal, InvalidOperation

from django.core.files.base import ContentFile
from django.db import transaction
from django.utils import timezone

from apps.audit.services import log_event
from apps.core import secrets
from apps.core.exceptions import BusinessRuleError
from apps.core.validators import is_valid_cpf, only_digits

from . import reader
from .models import AiSettings, FileStatus, JobStatus, ReadingFile, ReadingJob

MODULE = "concessao.leitura"
MAX_FILES = 40


# ================================================================== configuração
def settings_for(institution) -> AiSettings:
    s, _ = AiSettings.objects.get_or_create(institution=institution)
    return s


@transaction.atomic
def save_settings(institution, *, api_key: str | None, model: str | None, enabled: bool | None,
                  privacy_ack: bool | None, engine: str | None = None) -> AiSettings:
    s = settings_for(institution)
    if engine:
        if engine not in ("LOCAL", "ANTHROPIC"):
            raise BusinessRuleError("Motor de leitura inválido.")
        s.engine = engine
    if model:
        if model not in dict(reader.PRICES):
            raise BusinessRuleError("Modelo inválido.")
        s.model = model
    if api_key:
        # Sem regra fixa de formato: quem diz se a chave vale é a própria Anthropic (chamada mínima de teste)
        key = "".join(api_key.split())  # tira espaços e quebras de linha que vêm junto ao copiar
        if len(key) < 20:
            raise BusinessRuleError("Chave muito curta: copie a chave inteira (em console.anthropic.com › API Keys).")
        if key.startswith("sk-ant-admin"):
            raise BusinessRuleError("Esta é uma chave de ADMINISTRAÇÃO (Admin API key), que não lê documentos. "
                                    "Crie uma chave comum em console.anthropic.com › API Keys.")
        try:
            result = reader.test_key(key, s.model)
        except BusinessRuleError as e:
            raise BusinessRuleError(f"A Anthropic recusou a chave: {e}")
        s.api_key, s.key_hint = secrets.encrypt(key), key[-4:]
        s.last_test_at, s.last_test_result = timezone.now(), result[:300]
    if privacy_ack is not None:
        s.privacy_ack = privacy_ack
    if enabled is not None:
        if enabled and not (s.key_hint and s.privacy_ack):
            raise BusinessRuleError("Para ativar, cadastre a chave de API e confirme a ciência sobre os dados pessoais.")
        s.enabled = enabled
    if s.engine == "ANTHROPIC" and not s.enabled:
        raise BusinessRuleError("Para usar a inteligência artificial, cadastre a chave, confirme a ciência e ative-a. "
                                "Sem isso, use a leitura local gratuita.")
    s.save()
    log_event("UPDATE", module="admin.configuracoes", obj=s, object_repr="Leitura inteligente — configuração",
              extra={"motor": s.engine, "modelo": s.model, "ativo": s.enabled, "chave_final": s.key_hint})
    return s


def _key(s: AiSettings) -> str:
    if not s.key_hint:
        raise BusinessRuleError("Cadastre a chave de API da leitura inteligente.")
    return secrets.decrypt(s.api_key)


def test_settings(institution) -> str:
    s = settings_for(institution)
    try:
        msg = reader.test_key(_key(s), s.model)
    except BusinessRuleError as e:
        msg = f"Falhou: {e}"
    s.last_test_at, s.last_test_result = timezone.now(), str(msg)[:300]
    s.save(update_fields=["last_test_at", "last_test_result", "updated_at"])
    return s.last_test_result


# ================================================================== fila de leitura
@transaction.atomic
def create_job(institution, title: str, files, user) -> ReadingJob:
    s = settings_for(institution)
    if s.engine == "ANTHROPIC" and not s.enabled:
        raise BusinessRuleError("A leitura por inteligência artificial não está ativa. Configure-a ou use a leitura local.")
    if not files:
        raise BusinessRuleError("Envie os PDFs do processo.")
    if len(files) > MAX_FILES:
        raise BusinessRuleError(f"Envie no máximo {MAX_FILES} arquivos por leitura.")
    job = ReadingJob.objects.create(institution=institution, title=(title or "Processo")[:200], engine=s.engine)
    for i, f in enumerate(sorted(files, key=lambda x: x.name or "")):
        data = f.read()
        if not data.startswith(b"%PDF"):
            raise BusinessRuleError(f"{f.name}: não é um PDF válido.")
        if len(data) > reader.max_bytes(s.engine):
            raise BusinessRuleError(f"{f.name}: acima de {reader.max_bytes(s.engine) // (1024 * 1024)} MB, divida o arquivo.")
        rf = ReadingFile(institution=institution, job=job, file_name=(f.name or "documento.pdf")[:255],
                         file_size=len(data), sha256=hashlib.sha256(data).hexdigest(), order=i)
        rf.file.save(f"{rf.sha256[:16]}.pdf", ContentFile(data), save=False)
        rf.save()
    log_event("CREATE", module=MODULE, obj=job, object_repr=f"Leitura inteligente — {job.title}",
              extra={"arquivos": len(files)})
    return job


def _decorate(rf: ReadingFile, data: dict) -> dict:
    """Numera documentos e campos e prepara a conferência (valor original guardado, confirmação pendente)."""
    for di, d in enumerate(data.get("documentos", [])):
        d["id"] = f"{rf.pk}:{di}"
        d["tipo_display"] = reader.DOC_TYPES.get(d["tipo"], d["tipo"])
        for ci, c in enumerate(d.get("campos", [])):
            c.update(id=f"{rf.pk}:{di}:{ci}", original=c["valor"], confirmado=False, ignorado=False,
                     rotulo=c.get("rotulo") or reader.FIELDS.get(c["chave"], c["chave"]))
    return data


LOCAL_PAGES_PER_CALL = 6  # páginas lidas EM PARALELO por chamada (~5 s por página); a tela mostra o andamento


def _read_local(rf: ReadingFile):
    """Leitura local: OCR de algumas páginas por chamada; ao terminar o arquivo, extrai os dados."""
    from concurrent.futures import ThreadPoolExecutor

    import pymupdf

    from . import ocr

    with rf.file.open("rb") as fh:
        content = fh.read()
    total = pymupdf.open(stream=content, filetype="pdf").page_count
    if not rf.pages_total:
        rf.pages_total = total

    def read_page(n):  # cada página com o seu próprio documento aberto (o PyMuPDF não é seguro entre threads)
        page = pymupdf.open(stream=content, filetype="pdf")[n]
        original = page.rotation
        lines, used = ocr.page_lines(page)
        return {"n": n + 1, "linhas": lines, "ocr": used, "tamanho": [round(page.rect.width, 1), round(page.rect.height, 1)],
                "rotacao": page.rotation if used and page.rotation != original else None}

    pages = rf.result.get("_paginas", [])
    batch = list(range(rf.pages_done, min(rf.pages_done + LOCAL_PAGES_PER_CALL, total)))
    with ThreadPoolExecutor(max_workers=max(1, len(batch))) as ex:
        pages.extend(ex.map(read_page, batch))
    rf.pages_done = batch[-1] + 1 if batch else rf.pages_done
    rf.result = {"_paginas": pages}
    if rf.pages_done >= rf.pages_total:
        data = ocr.extract(rf.file_name, pages)
        data["tamanhos"] = {str(p["n"]): p["tamanho"] for p in pages}
        rf.pages = pages  # guardadas para a busca nos documentos
        rf.result, rf.status, rf.error = _decorate(rf, data), FileStatus.LIDO, ""
        rf.model, rf.read_at = "ocr-local", timezone.now()


def read_next(job: ReadingJob, user) -> dict:
    """Lê o próximo pedaço da fila (um arquivo com IA, ou algumas páginas com OCR local)."""
    if job.status != JobStatus.LENDO:
        raise BusinessRuleError("Esta leitura já terminou.")
    rf = job.files.filter(status=FileStatus.PENDENTE).first()
    if rf is not None and job.engine == "LOCAL":
        try:
            _read_local(rf)
        except BusinessRuleError as e:
            rf.status, rf.error = FileStatus.ERRO, str(e)
        except Exception as e:  # PDF corrompido, protegido por senha etc.
            rf.status, rf.error = FileStatus.ERRO, f"Não foi possível ler o PDF: {type(e).__name__}"
        rf.save()
    elif rf is not None:
        s = settings_for(job.institution)
        try:
            with rf.file.open("rb") as fh:
                data, inp, out = reader.read_pdf(_key(s), s.model, fh.read(), rf.file_name)
            rf.result, rf.status, rf.error = _decorate(rf, data), FileStatus.LIDO, ""
            rf.model, rf.input_tokens, rf.output_tokens, rf.read_at = s.model, inp, out, timezone.now()
        except BusinessRuleError as e:
            rf.status, rf.error = FileStatus.ERRO, str(e)
        rf.save()
    if not job.files.filter(status=FileStatus.PENDENTE).exists():
        scope_fields(job)
        job.status, job.checks = JobStatus.CONFERENCIA, run_checks(job)
        job.save(update_fields=["status", "checks", "updated_at"])
    return progress(job)


def retry_file(rf: ReadingFile):
    if rf.job.status not in (JobStatus.LENDO, JobStatus.CONFERENCIA) or rf.status == FileStatus.PENDENTE:
        raise BusinessRuleError("Este arquivo não pode ser lido de novo agora (leitura aplicada ou já na fila).")
    rf.status, rf.error, rf.pages_done, rf.result, rf.pages = FileStatus.PENDENTE, "", 0, {}, []
    rf.save(update_fields=["status", "error", "pages_done", "result", "pages", "updated_at"])
    job = rf.job
    job.status = JobStatus.LENDO
    job.save(update_fields=["status", "updated_at"])


def progress(job: ReadingJob) -> dict:
    files = list(job.files.defer("pages", "result"))
    done = sum(1 for f in files if f.status != FileStatus.PENDENTE)
    inp, out = sum(f.input_tokens for f in files), sum(f.output_tokens for f in files)
    model = next((f.model for f in files if f.model), settings_for(job.institution).model)
    return {"total": len(files), "lidos": done, "erros": sum(1 for f in files if f.status == FileStatus.ERRO),
            "situacao": job.status, "tokens_entrada": inp, "tokens_saida": out, "motor": job.engine,
            "paginas": sum(f.pages_total for f in files), "paginas_lidas": sum(f.pages_done for f in files),
            "custo_estimado_usd": 0.0 if job.engine == "LOCAL" else reader.cost_usd(model, inp, out)}


@transaction.atomic
def review_row(job: ReadingJob, doc_id: str, index: int, column: str, value) -> dict:
    """Correção de uma célula da tabela de frequência da CTC (o OCR erra números pequenos)."""
    if job.status != JobStatus.CONFERENCIA:
        raise BusinessRuleError("A leitura não está em conferência.")
    if column not in ("bruto", "faltas", "licencas", "suspensoes", "outras", "liquido"):
        raise BusinessRuleError("Coluna inválida.")
    file_id, di = doc_id.split(":")
    rf = job.files.get(pk=file_id)
    rows = rf.result["documentos"][int(di)]["frequencia"]
    if not 0 <= index < len(rows):
        raise BusinessRuleError("Linha inválida.")
    try:
        rows[index][column] = int(str(value).strip() or 0)
    except ValueError:
        raise BusinessRuleError("Informe um número de dias.")
    r = rows[index]
    if column != "liquido" and r.get("bruto") is not None:  # líquido = bruto − deduções (regra da certidão)
        r["liquido"] = r["bruto"] - sum(r.get(k) or 0 for k in ("faltas", "licencas", "suspensoes", "outras"))
    r["corrigido"] = True
    rf.save(update_fields=["result", "updated_at"])
    job.checks = run_checks(job)
    job.save(update_fields=["checks", "updated_at"])
    return rows[index]


# ================================================================== conferência pela equipe
def _find_field(job: ReadingJob, field_id: str):
    file_id, di, ci = field_id.split(":")
    rf = job.files.get(pk=file_id)
    return rf, rf.result["documentos"][int(di)]["campos"][int(ci)]


@transaction.atomic
def review_field(job: ReadingJob, field_id: str, *, value: str | None = None, confirm: bool | None = None,
                 ignore: bool | None = None):
    if job.status != JobStatus.CONFERENCIA:
        raise BusinessRuleError("A leitura não está em conferência.")
    rf, c = _find_field(job, field_id)
    if value is not None:
        c["valor"] = _iso_value(c["chave"], value)
        c["confirmado"] = True
    if confirm is not None:
        c["confirmado"] = confirm
    if ignore is not None:
        c["ignorado"] = ignore
        if not ignore and c.get("motivo"):
            c["restaurado"] = True  # a equipe decidiu usar o dado que o sistema tinha separado
    rf.save(update_fields=["result", "updated_at"])
    job.checks = run_checks(job)
    job.save(update_fields=["checks", "updated_at"])
    return c


@transaction.atomic
def confirm_all(job: ReadingJob, user=None) -> dict:
    """"Validar tudo": confirma de uma vez todos os campos ainda não conferidos (qualquer confiança), menos os
    ignorados/separados. Fica na auditoria quantos de confiança média/baixa foram confirmados sem revisão."""
    from apps.audit.services import log_event

    if job.status != JobStatus.CONFERENCIA:
        raise BusinessRuleError("A leitura não está em conferência.")
    n, by = 0, {"alta": 0, "media": 0, "baixa": 0}
    for rf in job.files.filter(status=FileStatus.LIDO):
        changed = False
        for d in rf.result.get("documentos", []):
            for c in d.get("campos", []):
                if not c.get("confirmado") and not c.get("ignorado"):
                    c["confirmado"], n, changed = True, n + 1, True
                    k = c.get("confianca", "")
                    by[k if k in by else "baixa"] += 1
        if changed:
            rf.save(update_fields=["result", "updated_at"])
    job.checks = run_checks(job)
    job.save(update_fields=["checks", "updated_at"])
    if n:
        log_event("UPDATE", module="concessao.leitura", obj=job, object_repr=f"Leitura — validar tudo ({n} campo(s))",
                  extra=by, user=user)
    return {"confirmados": n, **by}


@transaction.atomic
def confirm_high(job: ReadingJob) -> int:
    n = 0
    for rf in job.files.filter(status=FileStatus.LIDO):
        for d in rf.result.get("documentos", []):
            for c in d.get("campos", []):
                if c["confianca"] == "alta" and not c["confirmado"] and not c["ignorado"]:
                    c["confirmado"], n = True, n + 1
        rf.save(update_fields=["result", "updated_at"])
    job.checks = run_checks(job)
    job.save(update_fields=["checks", "updated_at"])
    return n


# ================================================================== conferências automáticas
def _norm(s: str) -> str:
    s = unicodedata.normalize("NFKD", s or "").encode("ascii", "ignore").decode()
    return re.sub(r"\s+", " ", s).strip().upper()


def _int(v) -> int:
    try:
        return int(re.sub(r"[^\d-]", "", str(v)) or 0)
    except ValueError:
        return 0


def _money(v) -> Decimal | None:
    """Aceita 1234.56, 1234,56 e 1.234,56 (formato brasileiro dos contracheques)."""
    if v in (None, ""):
        return None
    txt = str(v).replace("R$", "").replace(" ", "").strip()
    if "," in txt:
        txt = txt.replace(".", "").replace(",", ".")
    try:
        return Decimal(txt)
    except InvalidOperation:
        return None


def _date(v) -> date | None:
    """Aceita aaaa-mm-dd e dd/mm/aaaa (data digitada pela equipe no formato brasileiro)."""
    t = str(v or "").strip()
    m = re.fullmatch(r"(\d{1,2})/(\d{1,2})/(\d{4})", t)
    if m:
        t = f"{m[3]}-{int(m[2]):02d}-{int(m[1]):02d}"
    try:
        return date.fromisoformat(t[:10])
    except ValueError:
        return None


def _iso_value(key: str, value: str) -> str:
    """Datas e competências corrigidas pela equipe ficam guardadas no formato interno (aaaa-mm-dd / aaaa-mm)."""
    v = value.strip()
    if re.fullmatch(r"\d{1,2}/\d{1,2}/\d{4}", v):
        d = _date(v)
        return d.isoformat() if d else v
    m = re.fullmatch(r"(\d{1,2})/(\d{4})", v)
    if m and "competencia" in key:
        return f"{m[2]}-{int(m[1]):02d}"
    return v


def documents(job: ReadingJob):
    for rf in job.files.filter(status=FileStatus.LIDO).order_by("order"):
        for d in rf.result.get("documentos", []):
            yield rf, d


def _fields(job, key):
    for rf, d in documents(job):
        for c in d.get("campos", []):
            if c["chave"] == key and not c["ignorado"] and c["valor"]:
                yield rf, d, c


def _ref(rf, d, c=None):
    return {"arquivo": rf.file_name, "arquivo_id": str(rf.pk), "documento": d["tipo_display"],
            "pagina": c["pagina"] if c else d["pagina_inicial"], "campo": c["id"] if c else None}


# documentos que citam OUTRAS pessoas e outros códigos (não servem para conferir a identidade do servidor)
OTHER_PEOPLE_DOCS = {"PORTARIA_OUTRA", "DESPACHO", "PARECER", "PUBLICACAO", "DECISAO_TCE", "CAPA_PROCESSO",
                     "CERTIDAO_CASAMENTO", "CERTIDAO_NASCIMENTO", "CERTIDAO_OBITO", "LEGISLACAO", "OUTRO"}


def _br_date(v) -> str:
    """aaaa-mm-dd → dd/mm/aaaa nas mensagens (o valor guardado continua no formato ISO)."""
    m = re.fullmatch(r"(\d{4})-(\d{2})-(\d{2})", str(v))
    return f"{m[3]}/{m[2]}/{m[1]}" if m else str(v)


def _by_ocr(d) -> bool:
    return "OCR" in (d.get("observacoes") or "") or d.get("legibilidade") == "regular"


def _name_key(v) -> str:
    """Nome sem códigos na frente ('100360 MARIA ...') e sem acentos."""
    return re.sub(r"^[\d\W]+", "", _norm(v or "")).strip()


def _merge_name_variants(vals: dict) -> dict:
    """Mesmo nome com variações (nome de casada/solteira, sobrenome a mais) conta como o mesmo servidor."""
    keys = sorted(vals, key=len, reverse=True)
    merged: dict = {}
    for k in keys:
        tk = k.split()
        home = next((m for m in merged if tk and m.split() and tk[0] == m.split()[0]
                     and (set(tk[1:]) & set(m.split()[1:]))), None)
        merged.setdefault(home or k, []).extend(vals[k])
    return merged


ACTIVE_PAYSLIP = ("Contracheque da época em que o servidor estava em ATIVIDADE: fica só como documento do processo "
                  "(não confirma dados da aposentadoria/pensão, não vai para a Deliberação 260 nem para a folha de benefícios).")
THIRD_PARTY = "Dado de OUTRA pessoa (o documento cita vários servidores ou terceiros): não é usado."
OTHER_MATRICULA = "Matrícula citada em documento de outro assunto: não é usada."


BENEFIT_DOCS = {"ATO", "PUBLICACAO", "MEMORIA_CALCULO", "DECISAO_TCE", "CERTIDAO_OBITO"}


def _ym(v) -> str:
    m = re.match(r"(\d{4})-(\d{2})", str(v or ""))
    if m:
        return f"{m[1]}-{m[2]}"
    m = re.match(r"(\d{2})/(\d{2})/(\d{4})", str(v or ""))
    return f"{m[3]}-{m[2]}" if m else ""


def _same_person(name: str, main: str) -> bool:
    a, b = _name_key(name).split(), _name_key(main).split()
    return bool(a and b and a[0] == b[0] and set(a[1:]) & set(b[1:]))


def is_active_payslip(d: dict, act_month: str = "") -> bool:
    """Contracheque que NÃO é de aposentado/pensionista: competência anterior ao ato de aposentadoria/pensão, ou sem
    nada que o identifique como de inativo (num processo de benefício, só o contracheque de inativo valida dados)."""
    if d.get("tipo") != "CONTRACHEQUE":
        return False
    get = {c["chave"]: c["valor"] for c in d.get("campos", [])}
    comp = _ym(get.get("contracheque.competencia"))
    if comp and act_month and comp < act_month:
        return True
    return "inativ" not in str(get.get("contracheque.situacao", "")).lower()


def scope_fields(job: ReadingJob) -> int:
    """Separa o que é do servidor NA SITUAÇÃO do processo (aposentado/pensionista) do que não é:
    - contracheques da época de atividade (matrícula/código e valores de ativo) ficam só como documento;
    - nomes, CPFs e matrículas de OUTRAS pessoas (portaria coletiva de férias, despachos, TCE...) são ignorados.
    Vale mesmo para dado já confirmado (esses dados nunca servem ao processo); cada um recebe o motivo e a equipe
    pode desfazer ("Voltar a usar") — o que ela desfez não é separado de novo."""
    files = list(job.files.filter(status=FileStatus.LIDO).order_by("order"))
    docs = [(rf, d) for rf in files for d in rf.result.get("documentos", [])]
    acts = sorted(_ym(c["valor"]) for _, d in docs for c in d.get("campos", [])
                  if c["chave"] in ("ato.data", "publicacao.data") and _ym(c["valor"]))
    act_month = acts[0] if acts else ""
    # processo de BENEFÍCIO (aposentadoria/pensão): só o contracheque de inativo confirma dados. Sem isso (documentos
    # de servidor em atividade, para a Folha de Ativos), o contracheque de ativo vale normalmente.
    benefit = bool(act_month) or any(d["tipo"] in BENEFIT_DOCS for _, d in docs)

    def own(d):
        return d["tipo"] not in OTHER_PEOPLE_DOCS

    names = _merge_name_variants({k: [1] for _, d in docs if own(d) for c in d.get("campos", [])
                                  if c["chave"] == "pessoa.nome" and (k := _name_key(c["valor"]))})
    for _, d in docs:
        if own(d):
            for c in d.get("campos", []):
                if c["chave"] == "pessoa.nome" and _name_key(c["valor"]):
                    home = next((m for m in names if _same_person(c["valor"], m)), None)
                    if home:
                        names[home].append(1)
    main = max(names, key=lambda k: len(names[k])) if names else ""
    cpfs = {only_digits(c["valor"]) for _, d in docs if own(d) for c in d.get("campos", [])
            if c["chave"] == "pessoa.cpf" and is_valid_cpf(only_digits(c["valor"]))}
    mats: dict[str, int] = {}
    for _, d in docs:
        if own(d) and d["tipo"] != "CONTRACHEQUE":
            for c in d.get("campos", []):
                if c["chave"] == "vinculo.matricula" and only_digits(c["valor"]):
                    mats[only_digits(c["valor"])] = mats.get(only_digits(c["valor"]), 0) + 1
    main_mat = max(mats, key=mats.get) if mats else ""

    n, touched = 0, set()

    def drop(rf, c, why):
        nonlocal n
        if not c["ignorado"] and not c.get("restaurado"):
            c["ignorado"], c["confirmado"], c["motivo"], n = True, False, why, n + 1
            touched.add(rf.pk)

    for rf, d in docs:
        if benefit and is_active_payslip(d, act_month):
            d["uso"], d["uso_motivo"] = "atividade", ACTIVE_PAYSLIP
            for c in d.get("campos", []):
                drop(rf, c, ACTIVE_PAYSLIP)
            touched.add(rf.pk)
            continue
        if own(d):
            continue
        stranger = any(c["chave"] == "pessoa.nome" and main and not _same_person(c["valor"], main)
                       for c in d.get("campos", []))
        for c in d.get("campos", []):
            k = c["chave"]
            if k == "pessoa.nome" and main and not _same_person(c["valor"], main):
                drop(rf, c, THIRD_PARTY)
            elif k == "pessoa.cpf" and cpfs and only_digits(c["valor"]) not in cpfs:
                drop(rf, c, THIRD_PARTY)
            elif k == "vinculo.matricula" and only_digits(c["valor"]) != main_mat:
                drop(rf, c, OTHER_MATRICULA)
            elif stranger and (k.startswith("pessoa.") or k.startswith("vinculo.")):
                drop(rf, c, THIRD_PARTY)
    for rf in files:
        if rf.pk in touched:
            rf.save(update_fields=["result", "updated_at"])
    return n


@transaction.atomic
def add_manual(job: ReadingJob, *, page: int, key: str = "", value: str = "", doc_type: str = "",
               page_end: int | None = None, file_id: str = "", use: str = "") -> dict:
    """Dado ou documento NÃO localizado pela leitura: a equipe aponta a página e digita o valor (ou marca as
    páginas de um documento). Entra como conferido, com a página para a evidência."""
    # marcar as páginas de um documento vale também depois de aplicada (conferência da Deliberação 260);
    # digitar o valor de um dado, só durante a conferência da leitura
    if job.status != JobStatus.CONFERENCIA and not (doc_type and job.status == JobStatus.APLICADO):
        raise BusinessRuleError("A leitura não está em conferência.")
    files = list(job.files.filter(status=FileStatus.LIDO).order_by("order"))
    rf = next((f for f in files if str(f.pk) == file_id), files[0] if files else None)
    if rf is None:
        raise BusinessRuleError("Não há arquivo lido nesta leitura.")
    if not 1 <= page <= max(rf.pages_total or page, 1):
        raise BusinessRuleError(f"Página inválida: o arquivo tem {rf.pages_total} página(s).")
    docs = rf.result.setdefault("documentos", [])
    if doc_type:
        if doc_type not in reader.DOC_TYPES:
            raise BusinessRuleError("Tipo de documento inválido.")
        end = max(page, page_end or page)
        docs.append({"id": f"{rf.pk}:{len(docs)}", "tipo": doc_type, "tipo_display": reader.DOC_TYPES[doc_type],
                     "titulo": "Marcado pela equipe", "pagina_inicial": page, "pagina_final": end,
                     "legibilidade": "boa", "observacoes": "Página(s) marcada(s) pela equipe.",
                     "campos": [], "frequencia": [], "rubricas": [], "manual": True})
        if use == "atividade":  # contracheque da época de atividade (mês anterior à inativação)
            docs[-1]["uso"], docs[-1]["uso_motivo"] = "atividade", ACTIVE_PAYSLIP
        out = docs[-1]
    else:
        if key not in reader.FIELDS or not str(value).strip():
            raise BusinessRuleError("Informe o dado e o valor.")
        di = next((i for i, d in enumerate(docs) if d.get("pagina_inicial") and
                   d["pagina_inicial"] <= page <= (d.get("pagina_final") or d["pagina_inicial"])), None)
        if di is None:
            docs.append({"id": f"{rf.pk}:{len(docs)}", "tipo": "OUTRO", "tipo_display": reader.DOC_TYPES["OUTRO"],
                         "titulo": "Marcado pela equipe", "pagina_inicial": page, "pagina_final": page,
                         "legibilidade": "boa", "observacoes": "", "campos": [], "frequencia": [], "rubricas": [],
                         "manual": True})
            di = len(docs) - 1
        campos = docs[di]["campos"]
        out = {"id": f"{rf.pk}:{di}:{len(campos)}", "chave": key, "rotulo": reader.FIELDS[key], "valor": str(value).strip(),
               "original": "", "pagina": page, "trecho": "Informado pela equipe", "confianca": "alta", "caixa": None,
               "confirmado": True, "ignorado": False, "manual": True}
        campos.append(out)
    rf.save(update_fields=["result", "updated_at"])
    job.checks = run_checks(job)
    job.save(update_fields=["checks", "updated_at"])
    from apps.audit.services import log_event

    log_event("UPDATE", module=MODULE, obj=job, object_repr=f"Leitura {job.title}: página(s) marcada(s) pela equipe",
              extra={"pagina": page, "tipo": doc_type, "dado": key})
    return out


def deliberacao260_coverage(job: ReadingJob) -> dict:
    """Preparação para a Deliberação 260: o que a leitura já encontrou (conferido ou não) e o que falta.
    Cada item traz a chave do dado (ou o tipo de documento) para a equipe apontar a página quando não foi localizado."""
    docs = list(documents(job))
    tipos = {d["tipo"] for _, d in docs if d.get("uso") != "atividade"}

    def K(label, *keys):
        found = [c for k in keys for _, _, c in _fields(job, k) if not c["ignorado"]]
        st = ("nao_localizado" if not found else "confirmado" if any(c["confirmado"] for c in found) else "identificado")
        return {"campo": label, "situacao": st, "chave": keys[0]}

    def D(label, *types):
        st = "identificado" if tipos & set(types) else "nao_localizado"
        return {"campo": label, "situacao": st, "tipo": types[0]}

    inativo = any(d["tipo"] == "CONTRACHEQUE" and d.get("uso") != "atividade" for _, d in docs)
    groups = [
        ("Identificação", [K("Nome", "pessoa.nome"), K("CPF", "pessoa.cpf"), K("Data de nascimento", "pessoa.data_nascimento"),
                           K("Endereço", "pessoa.endereco"), K("Matrícula", "vinculo.matricula"),
                           K("Nº do processo", "processo.numero")]),
        ("Vida funcional", [K("Cargo", "vinculo.cargo"), K("Data de admissão", "vinculo.data_admissao"),
                            D("Histórico funcional", "HISTORICO_FUNCIONAL")]),
        ("Tempo de contribuição", [D("CTC / mapa de tempo", "CTC"),
                                   D("Salários de contribuição", "HISTORICO_CONTRIBUICOES", "FICHA_FINANCEIRA")]),
        ("Ato concessório", [K("Nº do ato", "ato.numero"), K("Data do ato", "ato.data"),
                             K("Fundamentação", "ato.fundamentacao", "calculo.fundamentacao"),
                             K("Data da publicação", "publicacao.data"), K("Veículo da publicação", "publicacao.veiculo"),
                             K("Data do requerimento", "requerimento.data")]),
        ("Remuneração e proventos", [K("Valor dos proventos", "ato.valor_proventos", "calculo.valor_total"),
                                     {**D("Contracheque de aposentado/pensionista", "CONTRACHEQUE"),
                                      "situacao": "identificado" if inativo else "nao_localizado"},
                                     D("Memória de cálculo", "MEMORIA_CALCULO")]),
        ("Documentos do Anexo II", [D("Requerimento", "REQUERIMENTO"), D("Identidade e CPF", "RG_CPF"),
                                    D("Declaração de acumulação", "DECLARACAO_ACUMULACAO"),
                                    D("Ato concessório", "ATO"), D("Publicação do ato", "PUBLICACAO")]),
    ]
    items = [{"grupo": g, **f} for g, fields in groups for f in fields]
    return {"itens": items, "total": len(items),
            "confirmados": sum(1 for i in items if i["situacao"] == "confirmado"),
            "identificados": sum(1 for i in items if i["situacao"] == "identificado"),
            "nao_localizados": sum(1 for i in items if i["situacao"] == "nao_localizado")}


def declared_accumulation(job: ReadingJob) -> bool:
    """A declaração de acumulação do processo diz que o servidor ACUMULA cargo/emprego/proventos."""
    return any(str(c["valor"]).strip().upper().startswith("S") for _, _, c in _fields(job, "declaracao.acumula"))


def accumulation_hint(job: ReadingJob, own_registration: str = "") -> dict:
    """Sugestão para a Acumulação da Deliberação 260: a outra matrícula lida e a página da declaração."""
    decl = next(((d, c) for _, d, c in _fields(job, "declaracao.acumula")), None)
    mats = {only_digits(c["valor"]) for _, d, c in _fields(job, "vinculo.matricula")
            if d["tipo"] not in OTHER_PEOPLE_DOCS and d.get("uso") != "atividade" and only_digits(c["valor"])}
    others = sorted(m for m in mats if m != only_digits(own_registration))
    return {"acumula": declared_accumulation(job), "pagina": decl[1]["pagina"] if decl else None,
            "trecho": (decl[1].get("trecho") or "")[:200] if decl else "", "outras_matriculas": others}


def run_checks(job: ReadingJob) -> list[dict]:
    out = []

    def add(level, title, detail="", refs=None):
        out.append({"nivel": level, "titulo": title, "detalhe": detail, "refs": refs or []})

    # 1. Mesma pessoa nos documentos DO SERVIDOR (portarias coletivas, despachos, pareceres, publicações e
    #    decisões do TCE citam outras pessoas e outros códigos: não entram na comparação). Valor repetido igual é
    #    evidência (um campo consolidado com N fontes), não alerta.
    accumulates = declared_accumulation(job)
    for key, label, norm, level in (("pessoa.cpf", "CPF", only_digits, "erro"),
                                    ("pessoa.data_nascimento", "data de nascimento", str, "erro"),
                                    ("pessoa.nome", "nome", _name_key, "aviso"),
                                    ("vinculo.data_admissao", "data de admissão", str, "aviso"),
                                    ("vinculo.matricula", "matrícula", only_digits, "aviso")):
        vals, all_confirmed = {}, True
        for rf, d, c in _fields(job, key):
            if d["tipo"] in OTHER_PEOPLE_DOCS or not norm(c["valor"]):
                continue
            vals.setdefault(norm(c["valor"]), []).append(_ref(rf, d, c))
            all_confirmed = all_confirmed and c["confirmado"]
        if key == "pessoa.nome":
            vals = _merge_name_variants(vals)
        n = sum(len(v) for v in vals.values())
        cap = label[:1].upper() + label[1:]
        shown_vals = " × ".join(_br_date(v) for v in sorted(vals))
        refs_all = [r for refs in vals.values() for r in refs]
        if len(vals) > 1 and key == "vinculo.matricula" and accumulates:
            # acumulação declarada: duas matrículas = os dois cargos (não é erro de leitura)
            add("ok" if all_confirmed else "aviso",
                f"Matrículas diferentes — acumulação de cargos declarada{' (conferido pela equipe)' if all_confirmed else ''}",
                f"{shown_vals}: confirme a matrícula DESTE processo e ignore a do outro cargo (na Deliberação 260 ela vai "
                "para o Passo 7 — Acumulação).", refs_all)
        elif len(vals) > 1 and level == "aviso" and all_confirmed:
            add("ok", f"{cap}: valores diferentes conferidos pela equipe", shown_vals, refs_all)
        elif len(vals) > 1:
            add(level, f"{cap} diferente entre documentos do servidor — conferir",
                shown_vals + (" (pode ser código interno do sistema de folha, não a matrícula — ou outro cargo, se houver "
                              "acumulação)" if key == "vinculo.matricula" else ""), refs_all)
        elif len(vals) == 1:
            shown = _br_date(next(iter(vals)))
            if key == "pessoa.cpf":
                shown = f"***.{shown[3:6]}.{shown[6:9]}-**"
            add("ok", f"{cap} confirmado(a) em {n} documento(s): {shown}" if key != "pessoa.nome" else
                f"Nome do servidor consistente em {n} documento(s)", refs=next(iter(vals.values())))
    for rf, d, c in _fields(job, "pessoa.cpf"):
        if not is_valid_cpf(only_digits(c["valor"])):
            add("erro", "CPF com dígito verificador inválido", c["valor"], [_ref(rf, d, c)])
            break

    # 2. CTC: cada ano (bruto − deduções = líquido) e soma = total declarado
    for rf, d in documents(job):
        if d["tipo"] != "CTC" or not d.get("frequencia"):
            continue
        ocr = _by_ocr(d)  # leitura de folha digitalizada: diferença pode ser do OCR → "a conferir", não erro
        bad = [r for r in d["frequencia"] if r["bruto"] is not None and r["liquido"] is not None and
               r["bruto"] - sum(r[k] or 0 for k in ("faltas", "licencas", "suspensoes", "outras")) != r["liquido"]]
        for r in bad:
            add("aviso" if ocr else "erro", f"CTC: conta a conferir em {r['periodo']}" if ocr else f"CTC: conta errada em {r['periodo']}",
                f"bruto {r['bruto']} − deduções ≠ líquido {r['liquido']}" + (" (pode ser leitura do OCR: confira a página)" if ocr else ""),
                [{**_ref(rf, d), "pagina": r["pagina"]}])
        soma = sum(r["liquido"] or 0 for r in d["frequencia"])
        total = next((c for c in d["campos"] if c["chave"] == "ctc.total_liquido_dias" and not c["ignorado"]), None)
        if total and _int(total["valor"]) != soma:
            add("aviso" if ocr else "erro", "CTC: soma dos anos diferente do tempo líquido da certidão" + (" — conferir" if ocr else ""),
                f"soma {soma} dias × líquido certificado {total['valor']}"
                + (" (linhas não lidas ou números trocados pelo OCR; o total certificado é o que vale)" if ocr else ""),
                [_ref(rf, d, total)])
        elif not bad:
            add("ok", f"CTC conferida: {len(d['frequencia'])} período(s), {soma} dias líquidos")

        sus = [r for r in d["frequencia"] if r.get("suspeito") and not r.get("corrigido")]
        if sus:
            add("aviso", f"CTC: {len(sus)} período(s) com leitura duvidosa ajustados pelo sistema",
                "Confira com a página: " + ", ".join(r["periodo"] for r in sus) + " (linhas em amarelo).",
                [{**_ref(rf, d), "pagina": r["pagina"]} for r in sus])

    # 3. Contracheque / memória de cálculo: rubricas somam o total
    for rf, d in documents(job):
        if d["tipo"] not in ("CONTRACHEQUE", "MEMORIA_CALCULO") or not d.get("rubricas"):
            continue
        prov = sum((_money(r["valor"]) or 0 for r in d["rubricas"] if r["natureza"] == "provento"), Decimal(0))
        desc = sum((_money(r["valor"]) or 0 for r in d["rubricas"] if r["natureza"] == "desconto"), Decimal(0))
        key = "contracheque.total_proventos" if d["tipo"] == "CONTRACHEQUE" else "calculo.valor_total"
        total = next((c for c in d["campos"] if c["chave"] == key and not c["ignorado"]), None)
        name, ocr = d["tipo_display"], _by_ocr(d)
        lvl = "aviso" if ocr else "erro"
        why = " (rubricas lidas pelo OCR: confira a página; bases e valores informativos não entram na soma)" if ocr else ""
        if total and prov and _money(total["valor"]) is not None and _money(total["valor"]) != prov:
            add(lvl, f"{name}: proventos não somam o total" + (" — conferir" if ocr else ""),
                f"soma {prov} × total {total['valor']}{why}", [_ref(rf, d, total)])
        elif total and prov:
            add("ok", f"{name}: total de proventos confere ({prov})")
        tdesc = next((c for c in d["campos"] if c["chave"] == "contracheque.total_descontos"), None)
        if tdesc and desc and _money(tdesc["valor"]) is not None and _money(tdesc["valor"]) != desc:
            add(lvl, f"{name}: descontos não somam o total" + (" — conferir" if ocr else ""),
                f"soma {desc} × total {tdesc['valor']}{why}", [_ref(rf, d, tdesc)])

        liq = next((c for c in d["campos"] if c["chave"] == "contracheque.liquido" and not c["ignorado"]), None)
        tprov = next((c for c in d["campos"] if c["chave"] == "contracheque.total_proventos" and not c["ignorado"]), None)
        if liq and tprov and tdesc and None not in (_money(liq["valor"]), _money(tprov["valor"]), _money(tdesc["valor"])):
            if _money(tprov["valor"]) - _money(tdesc["valor"]) != _money(liq["valor"]):
                add(lvl, f"{name}: proventos − descontos não dá o líquido",
                    f"{tprov['valor']} − {tdesc['valor']} ≠ {liq['valor']}", [_ref(rf, d, liq)])

    # 4. Documentos esperados
    tipos = {d["tipo"] for _, d in documents(job)}
    is_pension = bool(tipos & {"CERTIDAO_OBITO"})
    needed = (["CERTIDAO_OBITO", "RG_CPF", "REQUERIMENTO"] if is_pension else
              ["RG_CPF", "REQUERIMENTO", "CONTRACHEQUE"])
    for t in needed:
        if t not in tipos:
            add("aviso", f"Documento não encontrado: {reader.DOC_TYPES[t]}")
    if not is_pension and not tipos & {"CTC", "HISTORICO_FUNCIONAL"}:
        add("aviso", "Sem CTC nem histórico funcional: o tempo de serviço não pôde ser lido")

    # 5. Comparação com o cadastro
    from apps.people.models import Person

    cpf = next((only_digits(c["valor"]) for _, _, c in _fields(job, "pessoa.cpf")), "")
    p = Person.objects.filter(institution=job.institution, cpf=cpf).first() if cpf else None
    if job.person_id and p and p.pk != job.person_id:
        add("erro", "O CPF dos documentos é de outra pessoa", f"escolhida: {job.person.name} × documentos: {p.name}")
    elif job.person_id and not cpf:
        add("ok", f"Pessoa escolhida pela equipe: {job.person.name} (os documentos não trazem CPF).")
    elif not cpf:
        add("aviso", "Nenhum CPF nos documentos: escolha a pessoa (ou junte esta leitura à do processo) antes de aplicar.")
    if p:
        nasc = next((c["valor"] for _, _, c in _fields(job, "pessoa.data_nascimento")), "")
        if nasc and p.birth_date and str(p.birth_date) != nasc[:10]:
            add("erro", "Data de nascimento diferente do cadastro", f"cadastro {p.birth_date:%d/%m/%Y} × documento {_br_date(nasc[:10])}")
        add("ok", f"Pessoa já cadastrada: {p.name}. Só os campos vazios serão completados.")
    elif cpf:
        add("aviso", "Pessoa ainda não cadastrada: será incluída em Servidores ao aplicar.")

    pend = sum(1 for _, d in documents(job) for c in d["campos"] if not c["confirmado"] and not c["ignorado"])
    if pend:
        add("aviso", f"{pend} dado(s) ainda não conferido(s)", "Confirme, corrija ou ignore cada dado antes de aplicar.")
    order = {"erro": 0, "aviso": 1, "ok": 2}
    return sorted(out, key=lambda x: order[x["nivel"]])


# ================================================================== aplicação ao cadastro
DOC_MAP = {"RG_CPF": "IDENTIDADE", "CTC": "CTC", "ATO": "ATO", "PUBLICACAO": "ATO", "CERTIDAO_OBITO": "CERT_OBITO",
           "CERTIDAO_CASAMENTO": "CERT_CASAMENTO", "CERTIDAO_NASCIMENTO": "CERT_NASC",
           "COMPROVANTE_RESIDENCIA": "RESIDENCIA", "LAUDO_MEDICO": "LAUDO", "HISTORICO_FUNCIONAL": "FICHA_FUNC",
           "CONTRACHEQUE": "CONTRACHEQUE", "FICHA_FINANCEIRA": "CONTRACHEQUE", "DECLARACAO_ACUMULACAO": "DECL_ACUMUL",
           "MEMORIA_CALCULO": "ATO", "HISTORICO_CONTRIBUICOES": "CONTRACHEQUE"}
DOC_LABEL = {"IDENTIDADE": "Documentos de identificação", "CTC": "Certidão de Tempo de Contribuição", "ATO": "Ato / portaria",
             "CERT_OBITO": "Certidão de óbito", "CERT_CASAMENTO": "Certidão de casamento", "CERT_NASC": "Certidão de nascimento",
             "RESIDENCIA": "Comprovante de residência", "LAUDO": "Laudo médico", "FICHA_FUNC": "Histórico funcional",
             "CONTRACHEQUE": "Contracheques / histórico de contribuições", "DECL_ACUMUL": "Declaração de acumulação"}


def _parts_by_type(docs: list[dict]) -> dict[str, list[tuple[int, int]]]:
    """Páginas de cada tipo de documento da pasta do servidor: {tipo: [(pág. inicial, pág. final)]}."""
    out: dict[str, list[tuple[int, int]]] = {}
    for d in docs:
        t, a = DOC_MAP.get(d.get("tipo")), d.get("pagina_inicial")
        if t and a:
            out.setdefault(t, []).append((int(a), int(d.get("pagina_final") or a)))
    return out


def _split_pdf(content: bytes, ranges: list[tuple[int, int]]) -> bytes:
    import pymupdf

    src, out = pymupdf.open(stream=content, filetype="pdf"), pymupdf.open()
    for a, b in ranges:
        out.insert_pdf(src, from_page=a - 1, to_page=min(b, src.page_count) - 1)
    return out.tobytes(garbage=3, deflate=True)


MARITAL = {"SOLTEIRO": 1, "SOLTEIRA": 1, "CASADO": 2, "CASADA": 2, "VIUVO": 3, "VIUVA": 3, "SEPARADO": 4,
           "SEPARADA": 4, "DIVORCIADO": 5, "DIVORCIADA": 5, "UNIAO ESTAVEL": 6}


def _value(job, key):
    """Primeiro valor CONFERIDO do campo (confirmado ou corrigido)."""
    return next((c["valor"] for _, _, c in _fields(job, key) if c["confirmado"]), "")


@transaction.atomic
def apply(job: ReadingJob, user, *, organ=None, segment: str = "", sex: str = "", ctc_use: dict | None = None) -> dict:
    from apps.cadastros.models import Position
    from apps.employment.models import EmploymentLink, EventType, FunctionalEvent
    from apps.people.models import Person
    from apps.people.services import upload_document
    from apps.previdencia.models import Averbacao

    job = ReadingJob.objects.select_for_update().get(pk=job.pk)
    if job.status != JobStatus.CONFERENCIA:
        raise BusinessRuleError("Só leituras em conferência podem ser aplicadas.")
    pend = [c for _, d in documents(job) for c in d["campos"] if not c["confirmado"] and not c["ignorado"]]
    if pend:
        raise BusinessRuleError(f"Ainda há {len(pend)} dado(s) sem conferência. Confirme, corrija ou ignore cada um.")
    if any(ch["nivel"] == "erro" for ch in run_checks(job)):
        raise BusinessRuleError("Há divergências marcadas como erro. Corrija os dados (ou ignore o dado errado) antes.")
    cpf = only_digits(_value(job, "pessoa.cpf"))
    if not is_valid_cpf(cpf):
        if job.person_id is None:
            raise BusinessRuleError("Os documentos não trazem um CPF válido: escolha a pessoa nesta leitura "
                                    "(ou junte-a à leitura do processo que tem o documento de identidade).")
        cpf = job.person.cpf
    elif job.person_id and job.person.cpf != cpf:
        raise BusinessRuleError("O CPF dos documentos é de outra pessoa que a escolhida nesta leitura.")
    summary = {"pessoa": [], "vinculo": [], "averbacoes": [], "frequencia": [], "documentos": [], "divergencias": []}

    # ---- pessoa (completa só o que está vazio; divergências ficam listadas, nunca sobrescritas)
    data = {
        "name": _value(job, "pessoa.nome").upper()[:150], "birth_date": _date(_value(job, "pessoa.data_nascimento")),
        "mother_name": _value(job, "pessoa.nome_mae").upper()[:150], "father_name": _value(job, "pessoa.nome_pai").upper()[:150],
        "rg_number": only_digits(_value(job, "pessoa.rg_numero"))[:20] or _value(job, "pessoa.rg_numero")[:20],
        "rg_issuer": _value(job, "pessoa.rg_orgao")[:20], "rg_uf": _value(job, "pessoa.rg_uf")[:2].upper(),
        "rg_date": _date(_value(job, "pessoa.rg_data")), "pis_pasep": only_digits(_value(job, "pessoa.pis_pasep"))[:11],
        "education": _value(job, "pessoa.escolaridade")[:60],
        "marital_status": MARITAL.get(_norm(_value(job, "pessoa.estado_civil")).replace("(A)", "").strip()),
    }
    sx = (sex or _value(job, "pessoa.sexo")).upper()[:1]
    data["sex"] = {"F": 1, "M": 2}.get(sx)
    person = Person.objects.filter(institution=job.institution, cpf=cpf).first()
    if person is None:
        falta = [label for key, label in (("name", "o nome (confirme o nome lido)"),
                                          ("birth_date", "a data de nascimento (confirme a data lida, em dd/mm/aaaa)"),
                                          ("sex", "o sexo (escolha no quadro Aplicar ao cadastro)")) if not data[key]]
        if falta:
            raise BusinessRuleError("Para incluir a pessoa falta " + " e ".join(falta) + ".")
        person = Person.objects.create(institution=job.institution, cpf=cpf,
                                       **{k: v for k, v in data.items() if v not in (None, "")})
        log_event("CREATE", module="cadastro.pessoas", obj=person, object_repr=f"{person.name} (leitura inteligente)")
        summary["pessoa"].append("Pessoa incluída no cadastro (Servidores)")
    else:
        changed = []
        for k, v in data.items():
            if v in (None, ""):
                continue
            cur = getattr(person, k)
            if cur in (None, ""):
                setattr(person, k, v)
                changed.append(k)
            elif str(cur).upper() != str(v).upper():
                summary["divergencias"].append(f"{Person._meta.get_field(k).verbose_name}: cadastro '{cur}' × documento '{v}'")
        if changed:
            person.save(update_fields=changed + ["updated_at"])
            log_event("UPDATE", module="cadastro.pessoas", obj=person,
                      object_repr=f"{person.name} — completado pela leitura inteligente", extra={"campos": changed})
            summary["pessoa"].append(f"Completados: {', '.join(Person._meta.get_field(k).verbose_name for k in changed)}")
        else:
            summary["pessoa"].append("Cadastro já completo — nada alterado")

    # ---- vínculo
    reg = only_digits(_value(job, "vinculo.matricula")) or _value(job, "vinculo.matricula")
    adm = _date(_value(job, "vinculo.data_admissao"))
    link = EmploymentLink.objects.filter(person=person, registration=reg).first() if reg else None
    if link is None and organ is not None and reg and adm and _value(job, "vinculo.cargo"):
        cargo = _value(job, "vinculo.cargo").upper()[:150]
        pos = Position.objects.filter(institution=job.institution, name__iexact=cargo).first() or \
            Position.objects.create(institution=job.institution, name=cargo)
        link = EmploymentLink.objects.create(
            institution=job.institution, person=person, organ=organ, position=pos, registration=reg[:20],
            public_service_start=adm, ente_start=adm, position_start=adm, career_start=adm,
            class_level=_value(job, "vinculo.carreira_nivel")[:50], segment=segment or "PREVIDENCIARIO",
            notes="Incluído pela leitura inteligente do processo (dados conferidos pela equipe).")
        log_event("CREATE", module="cadastro.vinculos", obj=link, object_repr=f"Vínculo {reg} — {person.name}")
        summary["vinculo"].append(f"Vínculo incluído: matrícula {reg}, {cargo}, admissão {adm:%d/%m/%Y}")
    elif link is not None:
        summary["vinculo"].append(f"Vínculo matrícula {reg} já existia — mantido")
    else:
        summary["vinculo"].append("Vínculo não incluído (escolha o órgão e confira matrícula, cargo e admissão)")

    # ---- CTCs: averbação (outro órgão/regime) ou frequência do próprio vínculo
    ctc_use = ctc_use or {}
    for rf, d in documents(job):
        if d["tipo"] != "CTC":
            continue
        use = ctc_use.get(d["id"], "IGNORAR")
        get = {c["chave"]: c["valor"] for c in d["campos"] if c["confirmado"] and not c["ignorado"]}
        if use == "AVERBACAO":
            ini, fim = _date(get.get("ctc.periodo_inicio")), _date(get.get("ctc.periodo_fim"))
            dias = _int(get.get("ctc.total_liquido_dias")) or sum(r["liquido"] or 0 for r in d["frequencia"])
            if not (ini and fim and dias):
                raise BusinessRuleError(f"CTC ({rf.file_name}): confira início, fim e total líquido para averbar.")
            num = get.get("ctc.numero", "")[:40]
            if num and Averbacao.objects.filter(person=person, certificate_number=num, active=True).exists():
                summary["averbacoes"].append(f"CTC {num} já averbada — mantida")
                continue
            av = Averbacao.objects.create(
                institution=job.institution, person=person,
                nature="01" if get.get("ctc.regime_origem", "").upper() == "RGPS" else "03",
                issuer=get.get("ctc.orgao_emissor", "Órgão emissor")[:150],
                issuer_cnpj=only_digits(get.get("ctc.cnpj_emissor", ""))[:14], certificate_number=num,
                certificate_date=_date(get.get("ctc.data_emissao")), start_date=ini, end_date=fim, certified_days=dias,
                notes="Incluída pela leitura inteligente (dados conferidos pela equipe).")
            log_event("CREATE", module="previdenciaria.averbacoes", obj=av, object_repr=f"Averbação {av.issuer}")
            summary["averbacoes"].append(f"Averbação: {av.issuer}, {ini:%d/%m/%Y} a {fim:%d/%m/%Y}, {dias} dias")
        elif use == "VINCULO":
            if link is None:
                raise BusinessRuleError("Para usar a CTC como frequência do vínculo, o vínculo precisa existir.")
            n = 0
            for r in d["frequencia"]:
                ded = sum(r[k] or 0 for k in ("faltas", "licencas", "suspensoes", "outras"))
                year = re.findall(r"(?:19|20)\d{2}", r["periodo"]) or re.findall(r"/(\d{2})\b", r["periodo"])
                if not ded or not year:
                    continue
                y = int(year[-1]) if len(year[-1]) == 4 else 2000 + int(year[-1])
                FunctionalEvent.objects.create(
                    institution=job.institution, link=link, event_type=EventType.FALTAS, start_date=date(y, 1, 1),
                    end_date=date(y, 12, 31), days=ded, with_pay=False, contributed=False, counts_as_service=False,
                    description=f"Deduções da CTC ({r['periodo']}): faltas {r['faltas'] or 0}, licenças "
                                f"{r['licencas'] or 0}, suspensões {r['suspensoes'] or 0}, outras {r['outras'] or 0}")
                n += ded
            summary["frequencia"].append(f"Deduções da CTC lançadas no vínculo: {n} dia(s)")

    # ---- arquivos no cadastro (documentos versionados)
    def _store(doc_type, content, name, description):
        up = ContentFile(content, name=name if name.lower().endswith(".pdf") else f"{name}.pdf")
        up.content_type = "application/pdf"
        try:
            upload_document(person, doc_type, up, description=description[:255])
            summary["documentos"].append(description)
        except BusinessRuleError as e:
            summary["documentos"].append(f"{description}: {e}")

    for rf in job.files.filter(status=FileStatus.LIDO):
        with rf.file.open("rb") as fh:
            content = fh.read()
        docs = rf.result.get("documentos", [])
        parts = _parts_by_type(docs)
        if len(docs) > 1 and parts:
            # PROCESSO INTEIRO num PDF: cada tipo de documento vira um PDF na pasta certa (com as folhas de origem)
            # e o processo completo fica guardado como "Processo administrativo (cópia integral)"
            for doc_type, ranges in parts.items():
                folhas = ", ".join(f"{a}" if a == b else f"{a}–{b}" for a, b in ranges)
                _store(doc_type, _split_pdf(content, ranges), f"{doc_type.lower()}_{rf.file_name}",
                       f"{DOC_LABEL.get(doc_type, doc_type)} — fls. {folhas} de {rf.file_name}")
            _store("PROCESSO", content, rf.file_name, f"Processo completo — {rf.file_name}")
        else:
            # arquivo de um documento só: o tipo reconhecido define a pasta
            doc_type = next((DOC_MAP[d["tipo"]] for d in docs if d["tipo"] in DOC_MAP), None)
            _store(doc_type or "OUTROS", content, rf.file_name, f"Processo — {rf.file_name}")

    job.status, job.person, job.applied_at, job.applied_summary = JobStatus.APLICADO, person, timezone.now(), summary
    job.save(update_fields=["status", "person", "applied_at", "applied_summary", "updated_at"])
    log_event("UPDATE", module=MODULE, obj=job, object_repr=f"Leitura aplicada ao cadastro — {person.name}",
              extra={k: len(v) for k, v in summary.items()})
    return summary
