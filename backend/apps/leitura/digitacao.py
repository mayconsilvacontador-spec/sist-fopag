"""
DUAS FORMAS DE TRABALHO na remessa da Deliberação 260 (pedido do usuário, dez/2026):

- LEITOR ..... os PDFs do processo são lidos (busca nos documentos, seleção na página) — `busca.py`;
- DIGITACAO .. a equipe digita os dados num formulário passo a passo, SEM PDF (o RPPS que não digitaliza os processos).

Os dois caminhos gravam no MESMO lugar (`ReadingJob.selections`, item do checklist com `digitado: true`), passam pelas
mesmas conferências e geram os mesmos arquivos do FATIMA (`busca.tce_files`). O RPPS escolhe em Configuração do RPPS ›
Forma de trabalho (`del260.forma_trabalho`: AMBOS | DIGITACAO | LEITOR).

Aqui também ficam:
- a PLANILHA DE SALÁRIOS da remessa (modelo Excel com os meses esperados já listados → importação para a grade);
- o RELATÓRIO DO QUE FALTA para gerar os arquivos (`pendencias`, tela e PDF), item a item, com onde achar o dado.
"""
import io
import re
from datetime import date
from decimal import Decimal

from django.db import transaction
from django.utils import timezone

from apps.audit.services import log_event
from apps.core.exceptions import BusinessRuleError

from .models import JobStatus, ReadingJob

MODULE = "concessao.leitura"
FORMAS = {"AMBOS": "Leitor de documentos e digitação", "DIGITACAO": "Só digitação", "LEITOR": "Só leitor de documentos"}
FATIMA_START = date(1994, 7, 1)  # o FATIMA pede os salários de contribuição desde a competência 07/1994


def forma_trabalho(inst) -> str:
    from apps.institutions.services import get_parameter

    v = str(get_parameter(inst, "del260.forma_trabalho", default="") or "").upper()
    return v if v in FORMAS else "AMBOS"


def check_mode(inst, mode: str) -> str:
    mode = (mode or "LEITOR").upper()
    if mode not in ("LEITOR", "DIGITACAO"):
        raise BusinessRuleError("Forma de trabalho inválida.")
    forma = forma_trabalho(inst)
    if forma != "AMBOS" and forma != mode:
        raise BusinessRuleError(f"Este RPPS está configurado para “{FORMAS[forma]}” (Configuração do RPPS › Forma de trabalho).")
    return mode


@transaction.atomic
def create(inst, title: str, user=None) -> ReadingJob:
    """Remessa por DIGITAÇÃO: sem PDF, já aberta para preencher."""
    check_mode(inst, "DIGITACAO")
    title = (title or "").strip()
    if len(title) < 3:
        raise BusinessRuleError("Informe o nome do servidor (ou uma descrição) para identificar a remessa.")
    from .services import settings_for

    job = ReadingJob.objects.create(institution=inst, title=title[:200], engine=settings_for(inst).engine,
                                    status=JobStatus.CONFERENCIA, mode="DIGITACAO", purpose="TCE")
    log_event("CREATE", module=MODULE, obj=job, object_repr=f"Remessa do TCE por digitação — {job.title}")
    return job


# ------------------------------------------------------------------ andamento (lista)
def fill_rate(job: ReadingJob) -> dict:
    """Obrigatórios preenchidos (mesma regra do checklist, sem ler as páginas — serve para a lista)."""
    from .busca import CHECKLIST, conditional

    sel = job.selections or {}
    req = [k for k, *_, r in CHECKLIST if r or conditional(k, sel)[1]]
    done = sum(1 for k in req if sel.get(k))
    return {"obrigatorios": len(req), "preenchidos": done, "pct": round(done * 100 / len(req)) if req else 0}


# ------------------------------------------------------------------ meses esperados de salário
def _month(v) -> tuple[int, int] | None:
    s = str(v or "")
    m = re.match(r"(\d{4})-(\d{2})", s)
    return (int(m.group(1)), int(m.group(2))) if m else None


def _prev(ym):
    y, m = ym
    return (y - 1, 12) if m == 1 else (y, m - 1)


def _next(ym):
    y, m = ym
    return (y + 1, 1) if m == 12 else (y, m + 1)


def expected_period(job: ReadingJob) -> dict:
    """Período em que o FATIMA espera salário mês a mês: do ingresso (nunca antes de 07/1994) até o mês anterior à data
    de validade do ato (ou o mês da última remuneração). Sem as datas, fica o período da própria grade."""
    sel = job.selections or {}
    grid = sel.get("salarios") or {}
    comps = sorted(grid)
    adm = _month((sel.get("vinculo.admissao") or {}).get("valor"))
    start = max(adm, (1994, 7)) if adm else None
    last = _month((sel.get("ultima.competencia") or {}).get("valor"))
    vig = _month((sel.get("ato.vigencia") or {}).get("valor"))
    end = last or (_prev(vig) if vig else None)
    notes = []
    if not start:
        notes.append("sem a data de ingresso: o início considerado é o primeiro mês informado")
        start = _month(comps[0]) if comps else None
    if not end:
        notes.append("sem a data de validade nem o mês da última remuneração: o fim considerado é o último mês informado")
        end = _month(comps[-1]) if comps else None
    months = []
    if start and end and start <= end:
        ym = start
        while ym <= end and len(months) < 800:
            months.append(f"{ym[0]}-{ym[1]:02d}")
            ym = _next(ym)
    return {"meses": months, "observacoes": notes}


def _ranges(comps: list[str]) -> list[str]:
    """['1994-07','1994-08','1995-01'] → ['07/1994 a 08/1994', '01/1995']"""
    out, run = [], []
    for c in comps:
        ym = _month(c)
        if run and _next(run[-1]) == ym:
            run.append(ym)
            continue
        if run:
            out.append(_fmt_run(run))
        run = [ym]
    if run:
        out.append(_fmt_run(run))
    return out


def _fmt_run(run):
    a, b = run[0], run[-1]
    return f"{a[1]:02d}/{a[0]}" if a == b else f"{a[1]:02d}/{a[0]} a {b[1]:02d}/{b[0]}"


# ------------------------------------------------------------------ planilha de salários
SHEET_COLUMNS = ["COMPETENCIA", "VALOR", "TIPO"]


def salary_template(job: ReadingJob) -> bytes:
    """Modelo Excel: uma linha por mês esperado (já preenchida com a competência e o que já está na grade)."""
    from openpyxl import Workbook
    from openpyxl.styles import Font, PatternFill

    wb = Workbook()
    ws = wb.active
    ws.title = "SALARIOS"
    ws.append(SHEET_COLUMNS)
    for c in ws[1]:
        c.font = Font(bold=True, color="FFFFFF")
        c.fill = PatternFill("solid", fgColor="8B1A1A")
    grid = (job.selections or {}).get("salarios") or {}
    from .busca import cell_value

    months = sorted(set(expected_period(job)["meses"]) | set(grid))
    for comp in months:
        cell = grid.get(comp)
        value = cell_value(cell)[0] if cell else None
        ws.append([f"{comp[5:]}/{comp[:4]}", float(value) if value is not None else None, "BASE"])
    for row in ws.iter_rows(min_row=2, min_col=2, max_col=2):
        for c in row:
            c.number_format = "#,##0.00"
    ws.column_dimensions["A"].width = 14
    ws.column_dimensions["B"].width = 16
    ws.column_dimensions["C"].width = 12
    help_ws = wb.create_sheet("COMO PREENCHER")
    for line in ("PLANILHA DE SALÁRIOS DE CONTRIBUIÇÃO — remessa da Deliberação 260 (FATIMA)", "",
                 "COMPETENCIA: mês/ano (ex.: 07/1994). Os meses esperados já vêm listados — do ingresso (ou 07/1994) até o "
                 "mês anterior à aposentadoria.",
                 "VALOR: valor em reais (ex.: 1234,56). Deixe em branco o mês sem informação (ele aparece como faltando).",
                 "TIPO: BASE = o valor é a base de contribuição; DESCONTO = o valor é o desconto previdenciário do mês "
                 "(o sistema divide pela alíquota da época).",
                 "", "Ao importar, os meses da planilha SUBSTITUEM os mesmos meses da grade. Meses fora da planilha não mudam.",
                 "O FATIMA pede TODOS os meses (100%), mesmo quando a média usa só os 80% maiores."):
        help_ws.append([line])
    help_ws.column_dimensions["A"].width = 120
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def _cell_money(v) -> Decimal | None:
    from .busca import _typed

    if v is None or str(v).strip() == "":
        return None
    if isinstance(v, (int, float, Decimal)):
        return Decimal(str(v)).quantize(Decimal("0.01"))
    return Decimal(_typed("dinheiro", str(v).strip()))


def _cell_comp(v) -> str:
    from datetime import datetime

    from .busca import _typed

    if isinstance(v, (datetime, date)):
        return f"{v.year}-{v.month:02d}"
    return _typed("competencia", str(v or "").strip())


@transaction.atomic
def import_salaries(job: ReadingJob, upload, user=None) -> dict:
    """Importa a planilha para a grade: confere TODAS as linhas antes de gravar (tudo ou nada)."""
    from openpyxl import load_workbook

    from .busca import _rate, _require_open, q2, salary_grid

    job = ReadingJob.objects.select_for_update().get(pk=job.pk)
    _require_open(job)
    if upload is None:
        raise BusinessRuleError("Envie a planilha (.xlsx).")
    try:
        wb = load_workbook(upload, read_only=True, data_only=True)
    except Exception:  # noqa: BLE001 — arquivo que não é Excel
        raise BusinessRuleError("Não foi possível abrir a planilha: use o modelo em Excel (.xlsx).")
    ws = wb["SALARIOS"] if "SALARIOS" in wb.sheetnames else wb.worksheets[0]
    rows = list(ws.iter_rows(values_only=True))
    if not rows:
        raise BusinessRuleError("A planilha está vazia.")
    head = [str(c or "").strip().upper() for c in rows[0]]
    try:
        ic, iv = head.index("COMPETENCIA"), head.index("VALOR")
    except ValueError:
        raise BusinessRuleError("A primeira linha tem de ter as colunas COMPETENCIA e VALOR (use o modelo).")
    it = head.index("TIPO") if "TIPO" in head else None
    errors, parsed = [], {}
    for n, r in enumerate(rows[1:], start=2):
        if not r or all(c in (None, "") for c in r):
            continue
        try:
            comp = _cell_comp(r[ic] if ic < len(r) else None)
            value = _cell_money(r[iv] if iv < len(r) else None)
            if value is None:
                continue  # mês sem valor = continua faltando
            mode = str((r[it] if it is not None and it < len(r) else "") or "BASE").strip().upper()
            if mode not in ("BASE", "DESCONTO"):
                raise BusinessRuleError("TIPO deve ser BASE ou DESCONTO.")
            if value <= 0:
                raise BusinessRuleError("valor tem de ser maior que zero.")
            base = value
            if mode == "DESCONTO":
                rate = _rate(job.institution, comp)
                if not rate:
                    raise BusinessRuleError("sem alíquota cadastrada para o mês (Configuração do RPPS › Alíquotas).")
                base = q2(value / rate)
            if comp in parsed:
                raise BusinessRuleError("mês repetido na planilha.")
            parsed[comp] = (base, value, mode)
        except BusinessRuleError as e:
            errors.append(f"Linha {n}: {e}")
    if errors:
        raise BusinessRuleError("Nada foi gravado. Corrija a planilha: " + "; ".join(errors[:15])
                                + (f" (e mais {len(errors) - 15})" if len(errors) > 15 else ""))
    if not parsed:
        raise BusinessRuleError("Nenhum mês com valor na planilha.")
    who = (user.get_full_name() or user.username) if user else ""
    data = dict(job.selections or {})
    grid = dict(data.get("salarios") or {})
    for comp, (base, value, mode) in parsed.items():
        grid[comp] = [{"valor": str(q2(base)), "lido": str(value), "modo": mode, "arquivo": "", "arquivo_nome": "planilha",
                       "pagina": None, "linha": None, "caixa": None, "trecho": "", "layout": "planilha", "digitado": True,
                       "por": who}]
    data["salarios"] = dict(sorted(grid.items()))
    job.selections = data
    job.save(update_fields=["selections", "updated_at"])
    log_event("UPDATE", module=MODULE, obj=job, object_repr=f"{job} — planilha de salários ({len(parsed)} mês(es))")
    return {"importados": len(parsed), "grade": salary_grid(job)}


# ------------------------------------------------------------------ relatório do que falta
SITUACOES = {"CONSTA": "Consta", "FALTA": "Falta", "CONFERIR": "Conferir", "SE_HOUVER": "Só se houver",
             "ANEXAR": "Anexar no FATIMA", "NAO_LOCALIZADO": "Não localizado"}
FILE_INFO = [  # (arquivo, nome no "Importar Arquivos" do FATIMA, itens de que depende, obrigatório)
    ("SalContr.txt", "Salário Contribuição", ["salarios", "vinculo.matricula", "processo.numero"], True),
    ("UltRemun.txt", "Última Remuneração", ["ultima.competencia", "ultima.rubricas", "vinculo.matricula", "processo.numero"], True),
    ("Provento.txt", "Proventos", ["proventos.rubricas", "vinculo.matricula", "processo.numero"], True),
    ("TempServAntes.txt", "Tempo Serviço Contribuição", ["tempo.certidoes"], False),
    ("Acumula.txt", "Acumulação", ["acumulacao.vinculos", "vinculo.matricula", "processo.numero"], False),
]


def _show(kind: str, v) -> str:
    s = str(v or "")
    if kind == "dinheiro" and s:
        try:
            return "R$ " + f"{Decimal(s):,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")
        except Exception:  # noqa: BLE001
            return s
    if kind == "cpf" and len(s) == 11:
        return f"{s[:3]}.{s[3:6]}.{s[6:9]}-{s[9:]}"
    if re.fullmatch(r"\d{4}-\d{2}-\d{2}", s):
        return "/".join(reversed(s.split("-")))
    if re.fullmatch(r"\d{4}-\d{2}", s):
        return f"{s[5:]}/{s[:4]}"
    if s in ("SIM", "NAO"):
        return "Sim" if s == "SIM" else "Não"
    return s


def _origin(v) -> str:
    o = v[0] if isinstance(v, list) and v else v
    if not isinstance(o, dict):
        return ""
    if o.get("digitado"):
        return "digitado" + (f" ({o['arquivo_nome']} pág. {o['pagina']} aberta)" if o.get("arquivo_nome") and o.get("pagina") else "")
    return f"{o.get('arquivo_nome', '')} pág. {o.get('pagina', '')}" if o.get("arquivo_nome") else ""


def pendencias(job: ReadingJob) -> dict:
    """O que falta (e o que conferir) para gerar os arquivos do FATIMA, item a item, com onde achar o dado."""
    from .ajuda import help_for
    from .busca import CHECKLIST, DOCS, STEPS, _files, _period, _rubric, acumula_fields, conditional
    from .rpps import aviso_forma_admissao, status as rpps_status

    sel = job.selections or {}
    leitor = job.mode != "DIGITACAO"
    steps = []
    for n, title in STEPS.items():
        items = []
        for key, label, step, kind, _q, prefer, required in CHECKLIST:
            show, cond = conditional(key, sel)
            if step != n or not show:
                continue
            required = required or cond
            v = sel.get(key)
            ajuda = help_for(key, prefer) or {}
            row = {"chave": key, "rotulo": label, "obrigatorio": required, "valor": "", "origem": _origin(v), "nota": ""}
            if kind == "salarios":
                row.update(_salary_row(job))
            elif kind == "linhas":
                lines = v or []
                row["valor"] = f"{len(lines)} linha(s)" if lines else ""
                bad = []
                for r in lines:
                    t = r.get("trecho", "")
                    if key == "tempo.certidoes" and not _period(t):
                        bad.append(t[:50])
                    if key in ("ultima.rubricas", "proventos.rubricas") and not _rubric(t):
                        bad.append(t[:50])
                    if key == "acumulacao.vinculos" and not acumula_fields(t):
                        bad.append(t[:50])
                if not lines:
                    row["situacao"] = "FALTA" if required else "SE_HOUVER"
                elif bad:
                    row["situacao"] = "CONFERIR"
                    row["nota"] = "Linha sem " + ("as duas datas" if key == "tempo.certidoes" else "órgão, matrícula e cargo" if key == "acumulacao.vinculos" else "valor") + ": " + "; ".join(bad[:3])
                else:
                    row["situacao"] = "CONSTA"
            else:
                val = v.get("valor") if isinstance(v, dict) else None
                row["valor"] = _show(kind, val)
                row["situacao"] = "CONSTA" if val else ("FALTA" if required else "SE_HOUVER")
                if key == "vinculo.forma_admissao" and val:
                    aviso = aviso_forma_admissao(job.institution, (sel.get("vinculo.admissao") or {}).get("valor"))
                    if aviso:
                        row.update(situacao="CONFERIR", nota=aviso)
            if row["situacao"] in ("FALTA", "SE_HOUVER") and not row["nota"]:
                row["nota"] = ajuda.get("onde", "")
            items.append(row)
        if n == 7:
            found = {d.get("tipo") for rf in _files(job) for d in (rf.result or {}).get("documentos", [])} if leitor else set()
            for label, kinds in DOCS:
                ok = bool(found & set(kinds))
                items.append({"chave": f"doc.{kinds[0]}", "rotulo": label, "obrigatorio": True, "valor": "", "origem": "",
                              "situacao": "CONSTA" if ok else ("NAO_LOCALIZADO" if leitor else "ANEXAR"),
                              "nota": "" if ok else "Anexar o PDF no passo 7 do FATIMA."})
        steps.append({"numero": n, "titulo": title, "itens": items})

    every = [i for s in steps for i in s["itens"]]
    req = [i for i in every if i["obrigatorio"]]
    faltam = [i for i in req if i["situacao"] == "FALTA"]
    conferir = [i for i in every if i["situacao"] == "CONFERIR"]

    files = []
    status_of = {i["chave"]: i["situacao"] for i in every}
    for name, label, deps, required in FILE_INFO:
        missing = [next(i["rotulo"] for i in every if i["chave"] == d) for d in deps
                   if status_of.get(d) in ("FALTA", "SE_HOUVER")]
        if name == "Acumula.txt" and "acumulacao.vinculos" not in status_of:
            files.append({"arquivo": name, "rotulo": label, "situacao": "NAO_SE_APLICA", "falta": [],
                          "texto": "Só quando o servidor acumula outro cargo, emprego ou proventos."})
            continue
        if name == "TempServAntes.txt" and status_of.get("tempo.certidoes") == "SE_HOUVER":
            files.append({"arquivo": name, "rotulo": label, "situacao": "NAO_SE_APLICA", "falta": [],
                          "texto": "Só se houver certidão (CTC) ou averbação de tempo anterior."})
            continue
        files.append({"arquivo": name, "rotulo": label, "situacao": "FALTA" if missing else "PRONTO", "falta": missing,
                      "texto": ("Falta: " + "; ".join(missing)) if missing else "Pode ser gerado."})
    passo1 = [i for i in steps[0]["itens"] if i["obrigatorio"] and i["situacao"] == "FALTA"]
    files.append({"arquivo": "Passo1_Informacoes_iniciais.txt", "rotulo": "Informações iniciais (digitar no FATIMA)",
                  "situacao": "FALTA" if passo1 else "PRONTO", "falta": [i["rotulo"] for i in passo1],
                  "texto": ("Falta: " + "; ".join(i["rotulo"] for i in passo1)) if passo1 else "Completo."})

    cfg = rpps_status(job.institution)
    config = [{"titulo": s["titulo"], "falta": s["falta"]} for s in cfg["secoes"] if s["obrigatorio"] and not s["ok"]]
    p = fill_rate(job)
    return {
        "remessa": job.title, "forma": "Digitação" if not leitor else "Leitor de documentos",
        "instituicao": job.institution.name, "gerado_em": timezone.localtime().isoformat(),
        "servidor": _show("texto", (sel.get("servidor.nome") or {}).get("valor")) or job.title,
        "matricula": (sel.get("vinculo.matricula") or {}).get("valor", ""),
        "processo": (sel.get("processo.numero") or {}).get("valor", ""),
        "resumo": {"obrigatorios": p["obrigatorios"], "preenchidos": p["preenchidos"], "pct": p["pct"],
                   "faltam": len(faltam), "conferir": len(conferir), "pronto": not faltam and not config},
        "configuracao": config, "arquivos": files, "passos": steps,
    }


def _salary_row(job: ReadingJob) -> dict:
    from .busca import salary_grid

    grid = (job.selections or {}).get("salarios") or {}
    exp = expected_period(job)
    have = {c for c, cell in grid.items() if cell}
    missing = [c for c in exp["meses"] if c not in have]
    g = salary_grid(job)
    notes = list(exp["observacoes"]) if have else ["Nenhum mês informado. Ficha financeira ou relatório da folha com a base de "
                                                   "contribuição de TODOS os meses, do ingresso (ou 07/1994) até a aposentadoria."]
    if exp["meses"]:
        notes.insert(0, f"Esperados {len(exp['meses'])} mês(es): {_fmt_run([_month(exp['meses'][0]), _month(exp['meses'][-1])])}")
    if missing:
        rs = _ranges(missing)
        notes.append(f"Faltam {len(missing)} mês(es): " + ", ".join(rs[:12]) + (" …" if len(rs) > 12 else ""))
    odd = [a["texto"] for a in g["alertas"] if a["tipo"] in ("padrao", "repetido")]
    if odd:
        notes.append("Conferir: " + " ".join(odd[:3]))
    situacao = "FALTA" if not have or missing else ("CONFERIR" if odd else "CONSTA")
    return {"valor": f"{len(have)} mês(es)" if have else "", "situacao": situacao, "nota": " · ".join(notes),
            "meses_faltando": len(missing), "faltando": _ranges(missing)}


# ------------------------------------------------------------------ PDF
CSS = """
* { font-family: sans-serif; }
body { font-size: 8.5pt; color: #222; }
h1 { font-size: 14pt; color: #8b1a1a; margin: 0 0 2px 0; }
h2 { font-size: 11pt; color: #8b1a1a; margin: 8px 0 4px 0; border-bottom: 1px solid #8b1a1a; }
p { margin: 2px 0; }
.muted { color: #666; }
.box { border: 1px solid #ccc; padding: 5px; margin: 4px 0; }
.ok { background-color: #eef7ee; border: 1px solid #7bb27b; padding: 5px; }
.bad { background-color: #fdecec; border: 1px solid #d98080; padding: 5px; }
.th { color: #fff; font-weight: bold; font-size: 8pt; }
.s-CONSTA, .s-PRONTO { color: #1d6b2f; font-weight: bold; }
.s-FALTA { color: #b42318; font-weight: bold; }
.s-CONFERIR { color: #b25e00; font-weight: bold; }
.s-SE_HOUVER, .s-ANEXAR, .s-NAO_LOCALIZADO, .s-NAO_SE_APLICA { color: #555; }
.nota { color: #555; font-size: 7.5pt; }
"""
LABEL = {**SITUACOES, "PRONTO": "Pronto", "NAO_SE_APLICA": "Não se aplica"}


def _esc(s) -> str:
    return str(s or "").replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def pdf(job: ReadingJob) -> bytes:
    """PDF do relatório: textos em HTML e tabelas desenhadas célula a célula (colunas fixas, cabeçalho repetido)."""
    import pymupdf

    job.refresh_from_db()
    r = pendencias(job)
    s = r["resumo"]
    gerado = timezone.localtime()
    X0, X1, TOP, BOTTOM, PAD = 36, 559, 36, 800, 3
    out, scratch = pymupdf.open(), pymupdf.open()
    sp = scratch.new_page(width=595, height=842)
    state = {"page": out.new_page(width=595, height=842), "y": TOP}

    def height(html, w):
        spare, _ = sp.insert_htmlbox(pymupdf.Rect(0, 0, w, 2000), html, css=CSS)
        return 2000 - spare

    def new_page():
        state["page"], state["y"] = out.new_page(width=595, height=842), TOP

    def block(html, keep=0):
        h = height(html, X1 - X0) + 4
        if state["y"] + h + keep > BOTTOM and state["y"] > TOP:
            new_page()
        state["page"].insert_htmlbox(pymupdf.Rect(X0, state["y"], X1, state["y"] + h + 2), html, css=CSS)
        state["y"] += h

    def row(cells, widths, head=False):
        hs = [height(c, w - 2 * PAD) for c, w in zip(cells, widths)]
        h = max(hs) + 2 * PAD
        return h, lambda: _draw(cells, widths, h, head)

    def _draw(cells, widths, h, head):
        pg, y, x = state["page"], state["y"], X0
        if head:
            pg.draw_rect(pymupdf.Rect(X0, y, X1, y + h), color=None, fill=(0.545, 0.102, 0.102))
        else:
            pg.draw_line((X0, y + h), (X1, y + h), color=(0.85, 0.85, 0.85), width=0.6)
        for c, w in zip(cells, widths):
            pg.insert_htmlbox(pymupdf.Rect(x + PAD, y + PAD, x + w - PAD, y + h), c, css=CSS)
            x += w
        state["y"] += h

    def table(title, header, widths, rows):
        hh, draw_head = row([f"<span class='th'>{_esc(t)}</span>" for t in header], widths, head=True)
        title_html = f"<h2>{title}</h2>"
        first = row(rows[0], widths)[0] if rows else 0
        block(title_html, keep=hh + first)
        draw_head()
        for cells in rows:
            h, draw = row(cells, widths)
            if state["y"] + h > BOTTOM:
                new_page()
                block(f"<h2>{title} (continuação)</h2>", keep=hh + h)
                row([f"<span class='th'>{_esc(t)}</span>" for t in header], widths, head=True)[1]()
            draw()
        state["y"] += 4

    block(f"""<h1>Relatório do que falta — remessa da Deliberação 260</h1>
<p class="muted">{_esc(r['instituicao'])} · gerado em {gerado:%d/%m/%Y %H:%M} · forma de trabalho: {_esc(r['forma'])}</p>
<div class="box"><b>Servidor:</b> {_esc(r['servidor'])} &nbsp; <b>Matrícula:</b> {_esc(r['matricula']) or '—'} &nbsp;
<b>Processo:</b> {_esc(r['processo']) or '—'}</div>
<div class="{'ok' if s['pronto'] else 'bad'}"><b>{'Tudo pronto para gerar os arquivos.' if s['pronto'] else
 f"Faltam {s['faltam']} informação(ões) obrigatória(s)" + (f" e {s['conferir']} a conferir" if s['conferir'] else "") + "."}</b>
 Obrigatórias preenchidas: {s['preenchidos']} de {s['obrigatorios']} ({s['pct']}%).</div>
<p class="muted">Como ler: <b>Falta</b> = obrigatório e ainda vazio; <b>Conferir</b> = preenchido, mas com ponto de atenção;
<b>Só se houver</b> = preencher apenas quando o caso tiver aquela situação; <b>Consta</b> = preenchido.</p>""")
    W2 = [150, 70, X1 - X0 - 220]
    if r["configuracao"]:
        table("Configuração do RPPS (vale para todas as remessas)", ["Parte", "Situação", "Falta"], W2,
              [[_esc(c["titulo"]), "<span class='s-FALTA'>Falta</span>", _esc("; ".join(c["falta"]) or "incompleta")]
               for c in r["configuracao"]])
    table("Arquivos para o FATIMA", ["Arquivo", "Situação", "O que falta"], W2,
          [[f"<b>{_esc(f['arquivo'])}</b><br/><span class='nota'>{_esc(f['rotulo'])}</span>",
            f"<span class='s-{f['situacao']}'>{LABEL[f['situacao']]}</span>", _esc(f["texto"])] for f in r["arquivos"]])
    W3 = [190, 70, X1 - X0 - 260]
    for st in r["passos"]:
        rows = []
        for i in st["itens"]:
            extra = i["nota"] if i["situacao"] != "CONSTA" else i["origem"]
            rows.append([f"{_esc(i['rotulo'])}{'' if i['obrigatorio'] else ' <span class=nota>(se houver)</span>'}",
                         f"<span class='s-{i['situacao']}'>{LABEL[i['situacao']]}</span>",
                         f"{_esc(i['valor'])}{'<br/>' if i['valor'] and extra else ''}<span class='nota'>{_esc(extra)}</span>"])
        table(f"Passo {st['numero']} — {_esc(st['titulo'])}", ["Informação", "Situação", "Valor / onde achar"], W3, rows)
    block("<p class='muted'>Relatório de conferência interna. Gerar os arquivos não é enviar: confira cada arquivo antes de "
          "importar no FATIMA.</p>")
    name = re.sub(r"[^\w .-]", "", str(r["servidor"]))[:60]
    for i, pg in enumerate(out):
        pg.insert_text((36, 824), f"Relatorio do que falta - {_ascii(name)} - pagina {i + 1} de {out.page_count}",
                       fontsize=7, color=(0.4, 0.4, 0.4))
    log_event("EXPORT", module=MODULE, obj=job, object_repr=f"{job} — relatório do que falta (PDF)")
    return out.tobytes()


def _ascii(s: str) -> str:
    import unicodedata

    return unicodedata.normalize("NFKD", s).encode("ascii", "ignore").decode()
