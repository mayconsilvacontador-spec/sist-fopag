"""
Remessa do TCE-RJ (Deliberação 260 / FATIMA) montada por BUSCA nos documentos do servidor.

Nada é digitado: o checklist (`CHECKLIST`) lista o que o FATIMA pede; cada item tem uma busca pronta (que a pessoa
pode mudar). A busca percorre as páginas já lidas (`ReadingFile.pages`, linhas com posição) e devolve os trechos
com os valores do tipo pedido (data, dinheiro, CPF...). Escolher um valor grava o dado com a ORIGEM (arquivo, página,
caixa) em `ReadingJob.selections`. Os salários de contribuição vêm de LINHAS de tabela (ficha financeira): cada valor
vai para o mês da coluna (ficha anual) ou do bloco (folha mensal antiga); desconto previdenciário vira base pela
alíquota da época. Daí sai o SalContr.txt do "Importar Arquivos" do FATIMA.
"""
import re
from collections import Counter
from datetime import date
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation

from django.db import transaction
from django.utils import timezone

from apps.audit.services import log_event
from apps.core.exceptions import BusinessRuleError

from .models import JobStatus, ReadingJob
from .ocr import plain

MODULE = "concessao.leitura"
ZERO = Decimal("0")
MONTHS = ["jan", "fev", "mar", "abr", "mai", "jun", "jul", "ago", "set", "out", "nov", "dez"]
MONEY = re.compile(r"(?<![\d,.])\d{1,3}(?:\.\d{3})*,\d{2}(?![\d,])|(?<![\d,.])\d+,\d{2}(?![\d,])")
DATE = re.compile(r"\b(\d{1,2})[/.-](\d{1,2})[/.-](\d{2,4})\b")
LONG_DATE = re.compile(r"\b(\d{1,2})\s+de\s+(janeiro|fevereiro|marco|abril|maio|junho|julho|agosto|setembro|outubro|"
                       r"novembro|dezembro)\s+de\s+(\d{4})\b")
LONG_MONTHS = ["janeiro", "fevereiro", "marco", "abril", "maio", "junho", "julho", "agosto", "setembro", "outubro",
               "novembro", "dezembro"]
CPF = re.compile(r"\b\d{3}\.?\d{3}\.?\d{3}-?\d{2}\b")
NUMBER = re.compile(r"\b\d[\d./-]*\d\b")

# (chave, rótulo, passo, tipo, busca pronta, tipos de documento preferidos, obrigatório)
# tipos: texto | data | dinheiro | cpf | numero | competencia | sim_nao | linhas | salarios
CHECKLIST = [
    ("servidor.nome", "Nome do servidor", 1, "texto", "nome", ["RG_CPF", "ATO", "CONTRACHEQUE"], True),
    ("servidor.cpf", "CPF", 1, "cpf", "cpf", ["RG_CPF", "CONTRACHEQUE"], True),
    ("servidor.nascimento", "Data de nascimento", 1, "data", "nascimento", ["RG_CPF", "CERTIDAO_NASCIMENTO", "FICHA_FINANCEIRA"], True),
    ("servidor.sexo", "Sexo", 1, "texto", "sexo", ["RG_CPF", "CERTIDAO_NASCIMENTO"], True),
    ("vinculo.matricula", "Matrícula", 1, "numero", "matricula", ["CONTRACHEQUE", "ATO", "FICHA_FINANCEIRA"], True),
    ("vinculo.cargo", "Cargo", 1, "texto", "cargo", ["ATO", "CONTRACHEQUE", "FICHA_FINANCEIRA"], True),
    ("processo.tipo", "Tipo de processo", 1, "opcao", "", [], True),
    ("pensao.processo_tce", "Pensão: nº do processo TCE-RJ da inatividade (ou “faleceu em atividade”)", 1, "texto", "inatividade", ["DECISAO_TCE", "ATO"], False),
    ("vinculo.cargo_inicial", "Cargo inicial (termo de posse)", 1, "texto", "cargo", ["TERMO_POSSE", "CTC", "ATO"], True),
    ("vinculo.carreira", "Carreira", 1, "texto", "carreira", ["TERMO_POSSE", "CTC", "FICHA_FINANCEIRA"], False),
    ("vinculo.admissao", "Data de ingresso no cargo (posse) — define INSS ou RPPS de origem", 1, "data", "posse", ["TERMO_POSSE", "FICHA_FINANCEIRA", "CTC", "CONTRACHEQUE", "HISTORICO_FUNCIONAL"], True),
    ("vinculo.forma_admissao", "Forma de admissão", 1, "opcao", "concurso", [], True),
    ("vinculo.previdencia_complementar", "Filiado à previdência complementar", 1, "sim_nao", "complementar", [], False),
    ("processo.numero", "Nº do processo na origem", 1, "numero", "processo", ["CAPA_PROCESSO", "ATO", "REQUERIMENTO"], True),
    ("ato.numero", "Nº do ato (portaria)", 1, "numero", "portaria", ["ATO"], True),
    ("ato.data", "Data do ato", 1, "data", "portaria", ["ATO"], True),
    ("ato.publicacao", "Data da publicação", 1, "data", "publicado", ["PUBLICACAO", "ATO"], True),
    ("ato.fundamentacao", "Fundamentação legal", 1, "texto", "artigo", ["ATO", "MEMORIA_CALCULO"], True),
    ("ato.vigencia", "Data de validade (início dos efeitos)", 1, "data", "efeitos", ["ATO"], True),
    ("ato.fundamentacao_fatima", "Fundamentação constitucional (lista do FATIMA)", 1, "opcao", "", [], True),
    ("requerimento.data", "Data do requerimento", 1, "data", "requerimento", ["REQUERIMENTO", "CAPA_PROCESSO"], False),
    ("ato.meio_publicacao", "Meio de publicação", 1, "texto", "publicado", ["PUBLICACAO", "ATO"], False),
    ("ato.natureza", "Natureza do ato", 1, "opcao", "", [], False),
    ("ato.legislacao_local", "Legislação local que fundamenta a concessão", 1, "texto", "lei", ["ATO", "MEMORIA_CALCULO"], False),
    ("ato.classificacao_validade", "Classificação da data de validade", 1, "opcao", "", [], False),
    ("ato.decisao_judicial", "Decorre de decisão judicial", 1, "sim_nao", "judicial", [], False),
    ("tempo.certidoes", "Períodos de CTC e averbação", 2, "linhas", "periodo", ["CTC", "AVERBACAO"], False),
    ("ultima.competencia", "Mês da última remuneração na atividade", 3, "competencia", "referencia", ["CONTRACHEQUE"], True),
    ("ultima.rubricas", "Rubricas da última remuneração", 3, "linhas", "vencimento", ["CONTRACHEQUE"], True),
    ("salarios", "Salários de contribuição (mês a mês)", 4, "salarios", "previdencia", ["FICHA_FINANCEIRA", "HISTORICO_CONTRIBUICOES"], True),
    ("calculo.media", "Média dos salários de contribuição", 4, "dinheiro", "media", ["MEMORIA_CALCULO"], False),
    ("proventos.valor", "Valor dos proventos", 5, "dinheiro", "proventos", ["ATO", "MEMORIA_CALCULO", "CONTRACHEQUE"], True),
    ("proventos.rubricas", "Parcelas dos proventos", 5, "linhas", "proventos", ["MEMORIA_CALCULO", "CONTRACHEQUE"], True),
    ("proventos.refixacao", "Houve refixação dos proventos depois da data de validade", 5, "sim_nao", "refixa", ["ATO", "PORTARIA_OUTRA"], False),
    ("acumulacao", "Acumulação de cargos", 6, "sim_nao", "acumula", ["DECLARACAO_ACUMULACAO"], True),
    # só aparece (e passa a ser obrigatório) quando "acumulacao" = SIM; vai para o Acumula.txt
    ("acumulacao.vinculos", "Outro vínculo acumulado (órgão, matrícula, município e cargo)", 6, "linhas", "acumula",
     ["DECLARACAO_ACUMULACAO"], False),
]


def conditional(key: str, sel: dict) -> tuple[bool, bool]:
    """(mostrar, obrigatório) dos itens que dependem de outra resposta: pensão → nº do processo da inatividade;
    acumula = SIM → dados do outro vínculo."""
    if key == "pensao.processo_tce":
        on = "pens" in plain(str((sel.get("processo.tipo") or {}).get("valor", "")))
        return on, on
    if key == "acumulacao.vinculos":
        on = (sel.get("acumulacao") or {}).get("valor") == "SIM"
        return on, on
    return True, False


ACUMULA_FIELDS = ("orgao", "matricula", "municipio", "cargo")


def acumula_fields(text: str) -> dict | None:
    """Linha do outro vínculo: "órgão | matrícula | município | cargo". Órgão e matrícula são CHAVE no leiaute do
    Acumula.txt (obrigatórios para importar); o cargo também é exigido aqui (o TCE confere a acumulação por ele)."""
    parts = [p.strip() for p in str(text or "").split("|")]
    if len(parts) != 4 or not parts[0] or not parts[1] or not parts[3]:
        return None
    return dict(zip(ACUMULA_FIELDS, parts))
def _options() -> dict:
    from apps.concessao.models import ActNature, ValidityClass

    from .planilha import FUNDAMENTACOES

    return {
        "processo.tipo": ["Aposentadoria", "Pensão de servidor civil", "Revisão"],
        "vinculo.forma_admissao": ["Concurso público", "Contrato temporário", "Contrato por prazo indeterminado",
                                   "Nomeação direta sem Concurso Público"],
        "ato.fundamentacao_fatima": [f for f, _ in FUNDAMENTACOES],
        "ato.natureza": [c.label for c in ActNature],
        "ato.classificacao_validade": [c.label for c in ValidityClass],
    }


STEPS = {1: "Informações iniciais", 2: "Tempo de contribuição", 3: "Última remuneração", 4: "Salário de contribuição",
         5: "Proventos", 6: "Acumulação", 7: "Documentos"}
# documentos que o FATIMA pede anexados (passo 7) e os tipos de documento da leitura que os atendem
DOCS = [("Ato de aposentadoria (portaria)", ["ATO"]), ("Publicação do ato", ["PUBLICACAO"]),
        ("Documento de identificação", ["RG_CPF", "CERTIDAO_NASCIMENTO", "CERTIDAO_CASAMENTO"]),
        ("Memória de cálculo dos proventos", ["MEMORIA_CALCULO"]),
        ("Contracheque do mês anterior à inativação", ["CONTRACHEQUE"]),
        ("Primeiro contracheque após a aposentadoria", ["CONTRACHEQUE"]),
        ("Ficha financeira", ["FICHA_FINANCEIRA", "HISTORICO_CONTRIBUICOES"]),
        ("Certidão de tempo de contribuição / averbação", ["CTC", "AVERBACAO"]),
        ("Declaração de acumulação de cargos", ["DECLARACAO_ACUMULACAO"])]
ITEMS = {c[0]: c for c in CHECKLIST}


def q2(v) -> Decimal:
    return Decimal(v).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def _money(s: str) -> Decimal | None:
    try:
        return Decimal(s.replace(".", "").replace(",", "."))
    except InvalidOperation:
        return None


def _iso(d: int, m: int, y: int) -> str | None:
    if y < 100:
        y += 2000 if y < 50 else 1900
    try:
        return date(y, m, d).isoformat()
    except ValueError:
        return None


# ------------------------------------------------------------------ páginas e tipos de documento
def _files(job: ReadingJob) -> list:
    """Arquivos da leitura, carregados uma vez por chamada (as páginas guardadas são um JSON grande)."""
    cache = getattr(job, "_files_cache", None)
    if cache is None:
        cache = list(job.files.order_by("order", "created_at"))
        job._files_cache = cache
    return cache


def _pages(job: ReadingJob):
    """(arquivo, página, tipo de documento) de todas as páginas já lidas."""
    for rf in _files(job):
        kinds = {}
        for d in (rf.result or {}).get("documentos", []):
            for n in range(d.get("pagina_inicial") or 1, (d.get("pagina_final") or d.get("pagina_inicial") or 1) + 1):
                kinds[n] = (d.get("tipo", "OUTRO"), d.get("tipo_display", d.get("tipo", "")))
        for p in rf.pages or []:
            yield rf, p, kinds.get(p["n"], ("OUTRO", "Outro documento"))


GOOD, FAIR = 82, 65  # confiança média do OCR por palavra (calibrada com processos reais: holerite ~88, ficha ~75, foto ~40)
LEVELS = {"BOA": "Boa", "MEDIA": "Média", "RUIM": "Ruim"}


def page_quality(page: dict) -> tuple[str, int, int]:
    """Legibilidade da página: (nível, confiança média 0-100, palavras). PDF digital (texto) = boa."""
    if not page.get("ocr"):
        return "BOA", 100, sum(len(c.get("w") or [1]) for ln in page["linhas"] for c in ln["chunks"])
    ws = [(c["c"], len(c.get("w") or [1])) for ln in page["linhas"] for c in ln["chunks"]]
    n = sum(w for _, w in ws)
    avg = round(sum(c * w for c, w in ws) / n) if n else 0
    if n < 15:
        return "RUIM", avg, n
    return ("BOA" if avg >= GOOD else "MEDIA" if avg >= FAIR else "RUIM"), avg, n


def quality(job: ReadingJob) -> dict:
    """Medidor do risco de leitura errada: por documento (páginas boas/médias/ruins) e no geral."""
    files, all_levels = [], []
    for rf in _files(job):
        pages = [(p["n"], *page_quality(p)) for p in rf.pages or []]
        if not pages:
            continue
        levels = [lv for _, lv, _, _ in pages]
        all_levels += levels
        words = sum(w for *_, w in pages) or 1
        avg = round(sum(a * w for _, _, a, w in pages) / words)
        bad = [n for n, lv, _, _ in pages if lv == "RUIM"]
        level = "RUIM" if len(bad) > len(pages) * 0.2 else ("BOA" if all(lv == "BOA" for lv in levels) else "MEDIA")
        files.append({"arquivo": str(rf.pk), "nome": rf.file_name, "nivel": level, "nivel_display": LEVELS[level], "confianca": avg,
                      "paginas": len(pages), "boas": levels.count("BOA"), "medias": levels.count("MEDIA"), "ruins": len(bad),
                      "paginas_ruins": bad})
    if not all_levels:
        return {"nivel": None, "arquivos": []}
    bad = all_levels.count("RUIM")
    overall = "RUIM" if bad > len(all_levels) * 0.2 else ("BOA" if all(lv == "BOA" for lv in all_levels) else "MEDIA")
    risk = {"BOA": "baixo", "MEDIA": "médio", "RUIM": "alto"}[overall]
    return {"nivel": overall, "nivel_display": LEVELS[overall], "risco": risk, "paginas": len(all_levels),
            "boas": all_levels.count("BOA"), "medias": all_levels.count("MEDIA"), "ruins": bad, "arquivos": files}


def indexed(job: ReadingJob) -> dict:
    files = _files(job)
    without = [f for f in files if f.status == "LIDO" and not f.pages]
    return {"arquivos": len(files), "paginas": sum(len(f.pages or []) for f in files),
            "sem_indice": [f.file_name for f in without], "sem_indice_ids": [str(f.pk) for f in without]}


def _words(line: dict) -> list[tuple[float, float, str]]:
    out = []
    for ch in line["chunks"]:
        y0, y1 = ch["b"][1], ch["b"][3]
        for x0, x1, t in ch.get("w") or [[ch["b"][0], ch["b"][2], ch["t"]]]:
            out.append((x0, x1, t, y0, y1))
    return out


def _box_of(line: dict, start: int, end: int) -> list[float]:
    """Caixa do trecho [start, end) do texto da linha (pelas palavras)."""
    pos, boxes = 0, []
    text = line["texto"]
    for x0, x1, t, y0, y1 in _words(line):
        i = text.find(t, pos)
        if i < 0:
            continue
        pos = i + len(t)
        if i < end and i + len(t) > start:
            boxes.append((x0, y0, x1, y1))
    if not boxes:
        b = [ch["b"] for ch in line["chunks"]]
        return [min(x[0] for x in b), min(x[1] for x in b), max(x[2] for x in b), max(x[3] for x in b)]
    return [round(min(b[0] for b in boxes), 1), round(min(b[1] for b in boxes), 1),
            round(max(b[2] for b in boxes), 1), round(max(b[3] for b in boxes), 1)]


def _line_box(line: dict) -> list[float]:
    b = [ch["b"] for ch in line["chunks"]]
    return [min(x[0] for x in b), min(x[1] for x in b), max(x[2] for x in b), max(x[3] for x in b)]


# ------------------------------------------------------------------ valores por tipo
def _values(line: dict, kind: str, after: int = 0) -> list[dict]:
    text = line["texto"]
    out = []

    def add(value, label, m_start, m_end):
        out.append({"valor": value, "texto": label, "caixa": _box_of(line, m_start, m_end)})

    if kind in ("data", "competencia"):
        for m in DATE.finditer(text):
            iso = _iso(int(m.group(1)), int(m.group(2)), int(m.group(3)))
            if iso:
                add(iso[:7] if kind == "competencia" else iso, m.group(0), m.start(), m.end())
        low = plain(text)
        for m in LONG_DATE.finditer(low):
            iso = _iso(int(m.group(1)), LONG_MONTHS.index(m.group(2)) + 1, int(m.group(3)))
            if iso:
                add(iso[:7] if kind == "competencia" else iso, text[m.start():m.end()], m.start(), m.end())
        if kind == "competencia":
            for m in re.finditer(r"\b(0?[1-9]|1[0-2])/(\d{4})\b", text):
                add(f"{m.group(2)}-{int(m.group(1)):02d}", m.group(0), m.start(), m.end())
            for m in re.finditer(r"\b(" + "|".join(MONTHS) + r")\w*[/ ]+(\d{2,4})\b", low):
                y = int(m.group(2))
                y = y + (2000 if y < 50 else 1900) if y < 100 else y
                add(f"{y}-{MONTHS.index(m.group(1)) + 1:02d}", text[m.start():m.end()], m.start(), m.end())
    elif kind == "dinheiro":
        for m in MONEY.finditer(text):
            if m.start() >= after or not out:
                add(str(_money(m.group(0))), m.group(0), m.start(), m.end())
    elif kind == "cpf":
        from apps.core.validators import is_valid_cpf

        for m in CPF.finditer(text):
            digits = re.sub(r"\D", "", m.group(0))
            if is_valid_cpf(digits):
                add(digits, m.group(0), m.start(), m.end())
    elif kind == "numero":
        for m in NUMBER.finditer(text[after:]):
            s, e = m.start() + after, m.end() + after
            if DATE.fullmatch(m.group(0)) or MONEY.fullmatch(m.group(0)):
                continue
            add(m.group(0), m.group(0), s, e)
    elif kind == "sim_nao":
        low = plain(text)
        neg = re.search(r"\bn(a|ã)o\s+(acumul|exerc|possu)", low)
        add("NAO" if neg else "SIM", "não acumula" if neg else "acumula", 0, len(text))
    elif kind == "texto":
        rest = text[after:].strip(" :-–.\t")
        rest = re.sub(r"^\s*[:\-–]\s*", "", rest)
        if len(rest) >= 2:
            add(rest[:160], rest[:160], after, len(text))
    return out


def search(job: ReadingJob, q: str, key: str | None = None, limit: int = 60) -> dict:
    """Trechos dos documentos com todos os termos da busca (sem acento, sem maiúsculas). Para o item do checklist,
    traz os valores do tipo pedido na linha (ou, se a linha só tem o rótulo, na linha de baixo)."""
    terms = [t for t in plain(q or "").split() if len(t) >= 2]
    if not terms:
        raise BusinessRuleError("Digite o que procurar (pelo menos 2 letras).")
    item = ITEMS.get(key) if key else None
    kind = item[3] if item else None
    prefer = item[5] if item else []
    hits = []
    for rf, page, (dtype, dname) in _pages(job):
        lines = page["linhas"]
        for i, ln in enumerate(lines):
            low = plain(ln["texto"])
            if not all(t in low for t in terms):
                continue
            pos = max(low.find(t) + len(t) for t in terms)
            values = []
            if kind and kind not in ("linhas", "salarios"):
                values = _values(ln, kind, after=pos)
                if not values and i + 1 < len(lines):  # rótulo numa linha, valor na de baixo
                    values = _values(lines[i + 1], kind)
            nxt = lines[i + 1]["texto"] if i + 1 < len(lines) else ""
            hits.append({"arquivo": str(rf.pk), "arquivo_nome": rf.file_name, "pagina": page["n"], "documento": dname,
                         "tipo_documento": dtype, "linha": i, "trecho": ln["texto"][:240], "seguinte": nxt[:240],
                         "caixa": _line_box(ln), "valores": values, "ocr": page.get("ocr", False),
                         "legibilidade": page_quality(page)[0],
                         "numeros": [m.group(0) for m in MONEY.finditer(ln["texto"])][:16],
                         "preferido": dtype in prefer})
    rank = {t: i for i, t in enumerate(prefer)}
    hits.sort(key=lambda h: (rank.get(h["tipo_documento"], 99), not h["valores"], h["arquivo_nome"], h["pagina"], h["linha"]))
    return {"busca": q, "total": len(hits), "resultados": hits[:limit], "indice": indexed(job)}


# ------------------------------------------------------------------ escolher dados
def _require_open(job: ReadingJob):
    if job.status not in (JobStatus.CONFERENCIA, JobStatus.APLICADO, "LENDO"):
        raise BusinessRuleError("Esta leitura não está aberta.")
    if job.remessa_concluida_em:
        raise BusinessRuleError("A remessa está concluída. Para alterar, clique em “Reabrir a remessa”.")


@transaction.atomic
def conclude(job: ReadingJob, user) -> dict:
    """Fecha a remessa: os dados já estão gravados; daqui em diante só leitura (e os arquivos), até reabrir."""
    job = ReadingJob.objects.select_for_update().get(pk=job.pk)
    if job.remessa_concluida_em:
        raise BusinessRuleError("A remessa já está concluída.")
    if job.status == "LENDO":
        raise BusinessRuleError("Espere terminar a leitura dos documentos.")
    ck = checklist(job)
    job.remessa_concluida_em, job.remessa_concluida_por = timezone.now(), user
    job.save(update_fields=["remessa_concluida_em", "remessa_concluida_por", "updated_at"])
    log_event("UPDATE", module=MODULE, obj=job, object_repr=f"{job} — remessa do TCE concluída",
              extra={"obrigatorios": ck["obrigatorios"], "preenchidos": ck["preenchidos"]})
    return {"concluida_em": job.remessa_concluida_em, "faltando": ck["obrigatorios"] - ck["preenchidos"]}


@transaction.atomic
def reopen(job: ReadingJob, user, reason: str) -> None:
    job = ReadingJob.objects.select_for_update().get(pk=job.pk)
    if not job.remessa_concluida_em:
        raise BusinessRuleError("A remessa não está concluída.")
    if len((reason or "").strip()) < 5:
        raise BusinessRuleError("Diga por que vai reabrir (mínimo de 5 caracteres).")
    job.remessa_concluida_em, job.remessa_concluida_por = None, None
    job.save(update_fields=["remessa_concluida_em", "remessa_concluida_por", "updated_at"])
    log_event("REOPEN", module=MODULE, obj=job, object_repr=f"{job} — remessa do TCE reaberta", justification=reason.strip())


@transaction.atomic
def select(job: ReadingJob, key: str, *, file_id: str, page: int, line: int, value=None, text: str = "", box=None, user=None) -> dict:
    """Grava o dado escolhido no resultado da busca, com a origem (arquivo, página, caixa). Linhas de tabela somam."""
    job = ReadingJob.objects.select_for_update().get(pk=job.pk)
    _require_open(job)
    item = ITEMS.get(key)
    if item is None or item[3] == "salarios":
        raise BusinessRuleError("Item do checklist inválido.")
    rf = job.files.filter(pk=file_id).first()
    pg = next((p for p in (rf.pages if rf else []) if p["n"] == int(page)), None)
    if pg is None or not 0 <= int(line) < len(pg["linhas"]):
        raise BusinessRuleError("Trecho não encontrado: faça a busca de novo.")
    ln = pg["linhas"][int(line)]
    src = {"arquivo": str(rf.pk), "arquivo_nome": rf.file_name, "pagina": int(page), "linha": int(line),
           "caixa": box or _line_box(ln), "trecho": ln["texto"][:240], "em": timezone.now().isoformat(),
           "por": (user.get_full_name() or user.username) if user else ""}
    data = dict(job.selections or {})
    if item[3] == "linhas":
        rows = list(data.get(key) or [])
        if any(r["arquivo"] == src["arquivo"] and r["pagina"] == src["pagina"] and r["linha"] == src["linha"] for r in rows):
            raise BusinessRuleError("Esta linha já foi escolhida.")
        rows.append({**src, "valores": [m.group(0) for m in MONEY.finditer(ln["texto"])]})
        data[key] = rows
    else:
        if value in (None, ""):
            raise BusinessRuleError("Escolha um valor do trecho.")
        data[key] = {**src, "valor": value, "texto": text or str(value)}
    job.selections = data
    job.save(update_fields=["selections", "updated_at"])
    return checklist(job)


def _typed(kind: str, value: str) -> str:
    """Valor digitado conferido pelo tipo do item (data dd/mm/aaaa, competência mm/aaaa, dinheiro 1.234,56, CPF)."""
    from apps.core.validators import is_valid_cpf

    v = (value or "").strip()
    if not v:
        raise BusinessRuleError("Digite o valor.")
    if kind == "data":
        m = DATE.fullmatch(v) or re.fullmatch(r"(\d{4})-(\d{2})-(\d{2})", v)
        iso = (_iso(int(m.group(1)), int(m.group(2)), int(m.group(3))) if m and len(m.group(1)) <= 2 else
               (v if m and _iso(int(m.group(3)), int(m.group(2)), int(m.group(1))) else None))
        if not iso:
            raise BusinessRuleError("Data inválida: use dd/mm/aaaa.")
        return iso
    if kind == "competencia":
        m = re.fullmatch(r"(\d{1,2})/(\d{4})", v) or re.fullmatch(r"(\d{4})-(\d{2})", v)
        if not m:
            raise BusinessRuleError("Competência inválida: use mm/aaaa.")
        y, mo = (int(m.group(2)), int(m.group(1))) if "/" in v else (int(m.group(1)), int(m.group(2)))
        if not 1 <= mo <= 12:
            raise BusinessRuleError("Mês inválido.")
        return f"{y}-{mo:02d}"
    if kind == "dinheiro":
        d = _money(v) if "," in v else (Decimal(v) if re.fullmatch(r"\d+(\.\d{1,2})?", v) else None)
        if d is None:
            raise BusinessRuleError("Valor inválido: use 1.234,56.")
        return str(q2(d))
    if kind == "cpf":
        digits = re.sub(r"\D", "", v)
        if not is_valid_cpf(digits):
            raise BusinessRuleError("CPF inválido.")
        return digits
    if kind == "opcao":
        return v[:300]
    if kind == "sim_nao":
        up = plain(v).upper()
        if up not in ("SIM", "NAO"):
            raise BusinessRuleError("Escolha SIM ou NÃO.")
        return up
    return v[:240]


@transaction.atomic
def type_value(job: ReadingJob, key: str, value: str, *, file_id: str = "", page: int | None = None, user=None) -> dict:
    """Dado DIGITADO (a página está ruim e a busca não acha): conferido pelo tipo e marcado como digitado; se a pessoa
    estava vendo uma página, ela fica como origem."""
    job = ReadingJob.objects.select_for_update().get(pk=job.pk)
    _require_open(job)
    item = ITEMS.get(key)
    if item is None or item[3] == "salarios":
        raise BusinessRuleError("Item do checklist inválido.")
    rf = job.files.filter(pk=file_id).first() if file_id else None
    src = {"arquivo": str(rf.pk) if rf else "", "arquivo_nome": rf.file_name if rf else "", "pagina": int(page) if rf and page else None,
           "linha": None, "caixa": None, "trecho": "", "digitado": True, "em": timezone.now().isoformat(),
           "por": (user.get_full_name() or user.username) if user else ""}
    data = dict(job.selections or {})
    if item[3] == "linhas":
        text = (value or "").strip()
        if len(text) < 3:
            raise BusinessRuleError("Digite a linha (ex.: período, rubrica e valor).")
        if key == "acumulacao.vinculos":
            f = acumula_fields(text)
            if not f:
                raise BusinessRuleError("Informe o outro vínculo assim: órgão | matrícula | município | cargo "
                                        "(órgão, matrícula e cargo são obrigatórios).")
            text = " | ".join(f[k] for k in ACUMULA_FIELDS)
        data[key] = list(data.get(key) or []) + [{**src, "trecho": text[:240], "valores": [m.group(0) for m in MONEY.finditer(text)]}]
    else:
        v = _typed(item[3], value)
        if item[3] == "opcao" and v not in _options().get(key, []):
            raise BusinessRuleError("Escolha uma das opções da lista.")
        data[key] = {**src, "valor": v, "texto": str(value).strip()[:300]}
    job.selections = data
    job.save(update_fields=["selections", "updated_at"])
    log_event("UPDATE", module=MODULE, obj=job, object_repr=f"{job} — {item[1]} digitado")
    return checklist(job)


@transaction.atomic
def set_salary(job: ReadingJob, competence: str, value: str, mode: str = "BASE", user=None) -> dict:
    """Mês digitado na grade (a ficha está ilegível): substitui o que havia no mês, fica marcado como digitado.
    Valor vazio apaga o mês. DESCONTO = o valor digitado é o desconto previdenciário (÷ alíquota da época)."""
    job = ReadingJob.objects.select_for_update().get(pk=job.pk)
    _require_open(job)
    comp = _typed("competencia", competence)
    data = dict(job.selections or {})
    grid = dict(data.get("salarios") or {})
    if not (value or "").strip():
        grid.pop(comp, None)
    else:
        typed = Decimal(_typed("dinheiro", value))
        base = typed
        if mode == "DESCONTO":
            rate = _rate(job.institution, comp)
            if not rate:
                raise BusinessRuleError(f"{comp}: sem alíquota cadastrada para o mês (Arrecadação › Alíquotas).")
            base = q2(typed / rate)
        grid[comp] = [{"valor": str(q2(base)), "lido": str(typed), "modo": mode, "arquivo": "", "arquivo_nome": "digitado",
                       "pagina": None, "linha": None, "caixa": None, "trecho": "", "layout": "manual", "digitado": True,
                       "por": (user.get_full_name() or user.username) if user else ""}]
    data["salarios"] = dict(sorted(grid.items()))
    job.selections = data
    job.save(update_fields=["selections", "updated_at"])
    log_event("UPDATE", module=MODULE, obj=job, object_repr=f"{job} — salário de {comp} digitado")
    return salary_grid(job)


@transaction.atomic
def clear(job: ReadingJob, key: str, index: int | None = None) -> dict:
    job = ReadingJob.objects.select_for_update().get(pk=job.pk)
    data = dict(job.selections or {})
    if key not in data:
        return checklist(job)
    if index is not None and isinstance(data[key], list):
        rows = list(data[key])
        if 0 <= index < len(rows):
            rows.pop(index)
        data[key] = rows
    else:
        data.pop(key)
    job.selections = data
    job.save(update_fields=["selections", "updated_at"])
    return checklist(job)


# ------------------------------------------------------------------ salários (linhas da ficha financeira)
def _year_of(page: dict) -> int | None:
    """Ano da ficha anual: "ANO DE 2010"; senão o ano solto (fora de data) no cabeçalho."""
    text = " ".join(ln["texto"] for ln in page["linhas"][:25])
    m = re.search(r"\bano\s+de\s+((?:19|20)\d{2})\b", plain(text))
    if m:
        return int(m.group(1))
    head = " ".join(ln["texto"] for ln in page["linhas"][:6])
    loose = [int(y) for y in re.findall(r"(?<![/\d.])((?:19|20)\d{2})(?![/\d])", head) if 1960 <= int(y) <= 2100]
    if loose:
        return loose[-1]
    years = Counter(int(y) for y in re.findall(r"\b((?:19|20)\d{2})\b", text) if 1960 <= int(y) <= 2100)
    return years.most_common(1)[0][0] if years else None


def _file_years(pages: list[dict]) -> dict[int, tuple[int | None, bool]]:
    """Ano de cada ficha anual do arquivo. Ano que deixaria meses no futuro foi lido errado: vale o ano da página anterior
    + 1 (marcado para conferir)."""
    today = timezone.localdate()
    out, prev = {}, None
    for pg in sorted(pages, key=lambda p: p["n"]):
        if not (_month_columns(pg, len(pg["linhas"])) or _money_columns(pg)):
            continue
        y, fixed = _year_of(pg), False
        if y is not None and y > today.year - (0 if today.month == 12 else 1) and prev and prev[1] is not None and prev[1] < y:
            if prev[0] == pg["n"] - 1 or y > today.year:
                y, fixed = prev[1] + 1, True
        if y is None and prev and prev[0] == pg["n"] - 1 and prev[1]:
            y, fixed = prev[1] + 1, True
        out[pg["n"]] = (y, fixed)
        prev = (pg["n"], y)
    return out


def _money_columns(page: dict) -> list[tuple[int, float]] | None:
    """Ficha anual com o cabeçalho dos meses ilegível: as colunas saem do alinhamento dos valores da página
    (12 colunas de mês, depois 13º e total, da esquerda para a direita)."""
    xs = sorted((x0 + x1) / 2 for ln in page["linhas"] for x0, x1, t, *_ in _words(ln) if MONEY.fullmatch(t))
    if len(xs) < 36:
        return None
    clusters = []
    for x in xs:
        if clusters and x - clusters[-1][-1] < 14:
            clusters[-1].append(x)
        else:
            clusters.append([x])
    big = [c for c in clusters if len(c) >= 3]
    if len(big) < 12:
        return None
    centers = [sum(c) / len(c) for c in big]
    return [(i + 1, centers[i]) for i in range(12)]


def _month_columns(page: dict, upto: int) -> list[tuple[int, float]] | None:
    """Cabeçalho Jan..Dez acima da linha: centro de cada coluna de mês (ficha financeira anual)."""
    for ln in reversed(page["linhas"][:upto]):
        cols = []
        for x0, x1, t, *_ in _words(ln):
            w = plain(t).strip(".:")
            if w[:3] in MONTHS and len(w) <= 9:
                cols.append((MONTHS.index(w[:3]) + 1, (x0 + x1) / 2))
        if len({m for m, _ in cols}) >= 6:
            return cols
    return None


OCR_DIGITS = str.maketrans({"O": "0", "o": "0", "D": "0", "d": "0", "Q": "0", "l": "1", "I": "1", "i": "1", "S": "5",
                            "s": "5", "B": "8", "b": "8", "Z": "2", "z": "2", "G": "6", "g": "9"})
MARKER = re.compile(r"^\W{0,8}([a-z0-9]{2})\s+(\S{2,4})/(\S{2,4})\b")  # ME (lido HE, NE...), CO, 13


SWAPS = {"8": "08", "0": "089", "6": "06", "9": "90", "3": "38", "5": "56"}


def _year_variants(yr: str) -> set[int]:
    """O OCR da impressão matricial troca 0 por 8, 6 ou 9: todos os anos possíveis do que foi lido."""
    digits = yr.translate(OCR_DIGITS)
    if not digits.isdigit() or len(digits) not in (2, 4):
        return set()
    out = {""}
    for d in digits[-2:]:
        out = {o + c for o in out for c in SWAPS.get(d, d)}
    return {int(o) + (2000 if int(o) < 50 else 1900) for o in out}


def _parse_marker(mon: str, yr: str) -> tuple[int, int] | None:
    mon = plain(mon)[:3]
    month = MONTHS.index(mon) + 1 if mon in MONTHS else None
    if month is None and len(mon) == 3:  # um caractere trocado pelo OCR ("Mai" lido "Mal")
        close = [i for i, m in enumerate(MONTHS) if sum(a == b for a, b in zip(m, mon)) == 2]
        month = close[0] + 1 if len(close) == 1 else None
    digits = yr.translate(OCR_DIGITS)
    if not month or not digits.isdigit():
        return None
    y = int(digits)
    y = y + (2000 if y < 50 else 1900) if y < 100 else y
    return (y, month) if 1960 <= y <= 2100 else None


def _marker_kind(code: str) -> str:
    if code[0] in "mhnwr" and code[1] in "eao":
        return "me"  # mensal ("ME", lido "HE", "NE"...)
    if code[0] in "cg" and code[1] in "o0q":
        return "co"  # complementar
    return "13"  # 13º e outros blocos (não entram na sequência mensal)


def _block_markers(page: dict, cont: int | None = None, window: tuple[int, int] | None = None) -> list[tuple[int, int, int, bool]]:
    """Folha mensal antiga (impressão matricial): blocos "ME Jun/99" (mensal), "CO Set/99" (complementar) e 13º.
    O OCR erra o mês/ano (0 lido 8...). Na mensal cada bloco é o mês seguinte: vale a sequência que a maioria dos
    blocos confirma — e, se vier `cont` (mês seguinte ao último bloco da página anterior), ela tem preferência.
    O bloco que não fecha é corrigido e marcado para conferir."""
    raw, years = [], {}
    for i, ln in enumerate(page["linhas"]):
        m = MARKER.search(ln["texto"].strip().lower())
        if m:
            raw.append([i, _marker_kind(m.group(1)), _parse_marker(m.group(2), m.group(3)), False])
            years[i] = _year_variants(m.group(3))
    monthly = [r for r in raw if r[1] == "me"]
    starts = Counter()
    for k, (i, _, ym, _) in enumerate(monthly):
        if ym:
            for y in years[i] or {ym[0]}:
                starts[y * 12 + ym[1] - 1 - k] += 1
    if cont is not None:
        starts[cont] += 0
    if window:
        starts = Counter({c: v for c, v in starts.items() if window[0] <= c and c + len(monthly) - 1 <= window[1]}) or starts

    def score(cand):  # mês e ano em separado; o ano vale se for uma das leituras possíveis do que o OCR viu
        pts = sum(2 * (ym[1] == (cand + k) % 12 + 1) + (2 if (cand + k) // 12 == ym[0] else
                                                            1 if (cand + k) // 12 in years[i] else 0)
                  for k, (i, _, ym, _) in enumerate(monthly) if ym)
        return pts + (1 if cand == cont else 0)

    anchor = max(starts, key=lambda c: (score(c), starts[c])) if starts else None
    if anchor is not None:
        for k, r in enumerate(monthly):
            exp = ((anchor + k) // 12, (anchor + k) % 12 + 1)
            if r[2] != exp:
                r[2], r[3] = exp, True
    # complementar e 13º: o mês do bloco mensal vizinho que tem o mesmo mês; senão o mensal seguinte (ou o anterior)
    me_pos = [(r[0], r[2]) for r in monthly if r[2]]
    for r in raw:
        if r[1] == "me" or not me_pos:
            continue
        after = next((ym for i, ym in me_pos if i > r[0]), None)
        before = next((ym for i, ym in reversed(me_pos) if i < r[0]), None)
        same = next((ym for ym in (after, before) if ym and r[2] and ym[1] == r[2][1]), None)
        target = same or after or before
        if target and r[2] != target:
            r[2], r[3] = target, True
    return [(i, ym[0], ym[1], fixed) for i, kind, ym, fixed in raw if ym]


def _file_markers(pages: list[dict]) -> dict[int, list]:
    """Blocos de todas as páginas do arquivo, em ordem: cada página continua a sequência da anterior."""
    window = None
    for pg in pages:  # "PERÍODO: Jan/1998 A Dez/2003" no cabeçalho da impressão: os blocos ficam dentro dele
        text = plain(" ".join(ln["texto"] for ln in pg["linhas"][:30]))
        m = re.search(r"peri\w{1,3}\W+(" + "|".join(MONTHS) + r")\w*/(\S{4})\D{1,6}(" + "|".join(MONTHS) + r")\w*/(\S{4})", text)
        if m:
            y0 = min(_year_variants(m.group(2)) or {0})
            ends = sorted(y for y in _year_variants(m.group(4)) if y >= y0)
            if y0 and ends:
                window = (y0 * 12 + MONTHS.index(m.group(1)), ends[0] * 12 + MONTHS.index(m.group(3)))
            break
    out, cont = {}, None
    for pg in sorted(pages, key=lambda p: p["n"]):
        marks = _block_markers(pg, cont, window)
        out[pg["n"]] = marks
        if marks:
            last = marks[-1]
            cont = last[1] * 12 + last[2]  # mês seguinte ao último bloco (índice ano*12 + mês-1 + 1)
    return out


def _block_month(page: dict, upto: int, all_pages: list[dict] | None = None) -> tuple[int, int, bool] | None:
    marks = _file_markers(all_pages)[page["n"]] if all_pages else _block_markers(page)
    found = [b for b in marks if b[0] <= upto]
    if found:
        return found[-1][1], found[-1][2], found[-1][3]
    return None


CODE = re.compile(r"\b\d{3}\s+[A-Za-zÀ-ú]")


def _value_after(line: dict, terms: list[str]) -> re.Match | None:
    """Impressão antiga com várias colunas de rubricas na mesma linha: o valor é o último número depois do termo
    buscado e antes do código da rubrica seguinte ("001 VENCIM 0,00 208,36 510 PREV ..." -> 208,36)."""
    text = line["texto"]
    low = plain(text)
    pos = max((low.find(t) + len(t) for t in terms if t in low), default=0)
    nxt = CODE.search(text, pos)
    end = nxt.start() if nxt else len(text)
    found = [m for m in MONEY.finditer(text) if pos <= m.start() < end]
    return found[-1] if found else None


def table_row(job: ReadingJob, file_id: str, page: int, line: int, q: str = "") -> dict:
    """Os valores da linha da ficha, cada um no seu mês: pelas colunas Jan..Dez (ficha anual) ou pelo mês do bloco."""
    rf = job.files.filter(pk=file_id).first()
    pg = next((p for p in (rf.pages if rf else []) if p["n"] == int(page)), None)
    if pg is None or not 0 <= int(line) < len(pg["linhas"]):
        raise BusinessRuleError("Linha não encontrada: faça a busca de novo.")
    ln = pg["linhas"][int(line)]
    cols = _month_columns(pg, int(line)) or _money_columns(pg)
    out, warnings = [], []
    layout = "coluna" if cols else "bloco"
    if cols:
        year, fixed = _file_years(rf.pages).get(pg["n"], (_year_of(pg), False))
        if not year:
            warnings.append("Não achei o ano na página.")
        elif fixed:
            warnings.append(f"Ano da ficha ilegível ou impossível: considerado {year} pela sequência — confira na página.")
        gap = min((abs(a[1] - b[1]) for a in cols for b in cols if a != b), default=40) / 1.6
        text = ln["texto"]
        pos = 0
        for x0, x1, t, y0, y1 in _words(ln):
            i = text.find(t, pos)
            pos = i + len(t) if i >= 0 else pos
            if not MONEY.fullmatch(t):
                continue
            cx = (x0 + x1) / 2
            month, dist = min(((m, abs(c - cx)) for m, c in cols), key=lambda v: v[1])
            if dist > gap:
                continue  # total do ano ou 13º, fora das colunas de mês
            if year:
                out.append({"competencia": f"{year}-{month:02d}", "valor": str(_money(t)), "texto": t,
                            "caixa": [round(x0, 1), round(y0, 1), round(x1, 1), round(y1, 1)]})
    else:
        ym = _block_month(pg, int(line), rf.pages)
        m = _value_after(ln, [t for t in plain(q).split() if len(t) >= 2])
        if not ym:
            warnings.append("Não achei o mês desta linha (cabeçalho Jan..Dez ou mês do bloco).")
        elif m:
            if ym[2]:
                warnings.append(f"Mês do bloco ilegível: considerado {ym[1]:02d}/{ym[0]} pela sequência — confira na página.")
            out.append({"competencia": f"{ym[0]}-{ym[1]:02d}", "valor": str(_money(m.group(0))), "texto": m.group(0),
                        "caixa": _box_of(ln, m.start(), m.end())})
    return {"arquivo": str(rf.pk), "arquivo_nome": rf.file_name, "pagina": int(page), "linha": int(line),
            "trecho": ln["texto"][:240], "meses": out, "avisos": warnings, "layout": layout}


def _rate(institution, comp: str) -> Decimal:
    from apps.folha.tax import rate_on

    y, m = (int(x) for x in comp.split("-"))
    return rate_on(institution, date(y, m, 1))


@transaction.atomic
def add_salary_rows(job: ReadingJob, rows: list[dict], mode: str, user=None) -> dict:
    """Leva as linhas escolhidas para a grade. `mode` BASE = o valor é a base; DESCONTO = desconto previdenciário,
    base = valor ÷ alíquota do servidor naquele mês (parâmetro folha.aliquota_segurado, com o histórico)."""
    job = ReadingJob.objects.select_for_update().get(pk=job.pk)
    _require_open(job)
    if mode not in ("BASE", "DESCONTO"):
        raise BusinessRuleError("Escolha se a linha é a base ou o desconto previdenciário.")
    data = dict(job.selections or {})
    grid = dict(data.get("salarios") or {})
    added, warnings = 0, []
    for r in rows:
        row = table_row(job, r["arquivo"], r["pagina"], r["linha"], r.get("busca", ""))
        warnings += [f"Pág. {row['pagina']}: {w}" for w in row["avisos"]]
        for m in row["meses"]:
            value = Decimal(m["valor"])
            base = value
            if mode == "DESCONTO":
                rate = _rate(job.institution, m["competencia"])
                if not rate:
                    warnings.append(f"{m['competencia']}: sem alíquota cadastrada para o mês (Arrecadação › Alíquotas).")
                    continue
                base = q2(value / rate)
            entry = {"valor": str(q2(base)), "lido": m["valor"], "modo": mode, "arquivo": row["arquivo"], "layout": row["layout"],
                     "arquivo_nome": row["arquivo_nome"], "pagina": row["pagina"], "linha": row["linha"],
                     "caixa": m["caixa"], "trecho": row["trecho"][:120], "por": (user.get_full_name() or user.username) if user else ""}
            cell = [e for e in grid.get(m["competencia"], []) if not (e["arquivo"] == entry["arquivo"] and
                    e["pagina"] == entry["pagina"] and e["linha"] == entry["linha"])]
            cell.append(entry)
            grid[m["competencia"]] = cell
            added += 1
    data["salarios"] = dict(sorted(grid.items()))
    job.selections = data
    job.save(update_fields=["selections", "updated_at"])
    return {"meses_incluidos": added, "avisos": warnings, "grade": salary_grid(job)}


@transaction.atomic
def remove_salary(job: ReadingJob, competence: str, index: int | None = None) -> dict:
    job = ReadingJob.objects.select_for_update().get(pk=job.pk)
    data = dict(job.selections or {})
    grid = dict(data.get("salarios") or {})
    if competence in grid:
        if index is None:
            grid.pop(competence)
        else:
            cell = list(grid[competence])
            if 0 <= index < len(cell):
                cell.pop(index)
            grid[competence] = cell
            if not cell:
                grid.pop(competence)
    data["salarios"] = grid
    job.selections = data
    job.save(update_fields=["selections", "updated_at"])
    return salary_grid(job)


def cell_value(cell: list[dict]) -> tuple[Decimal, bool]:
    """Valor do mês e se há repetição a resolver. Na impressão antiga, blocos diferentes do mesmo mês (mensal +
    complementar) SOMAM; o mesmo mês vindo de fichas/páginas de outro formato é repetição (fica o primeiro)."""
    if not cell:
        return ZERO, False
    blocks = [e for e in cell if e.get("layout") == "bloco" and e["arquivo"] == cell[0]["arquivo"]]
    if len(blocks) == len(cell) and len({(e["pagina"], e["linha"]) for e in cell}) == len(cell):
        return q2(sum((Decimal(e["valor"]) for e in cell), ZERO)), False
    return Decimal(cell[0]["valor"]), len(cell) > 1


def salary_grid(job: ReadingJob) -> dict:
    """Grade ano × mês como o passo 4 do FATIMA, com as conferências: mês repetido, mês faltando no meio do período,
    valor muito acima ou abaixo dos vizinhos."""
    grid = (job.selections or {}).get("salarios") or {}
    years: dict[int, dict] = {}
    values = {}
    for comp, cell in grid.items():
        y, m = (int(x) for x in comp.split("-"))
        value, dup = cell_value(cell)
        years.setdefault(y, {})[m] = {"competencia": comp, "valor": str(value) if cell else None, "fontes": cell,
                                      "repetido": dup, "soma": len(cell) > 1 and not dup}
        if cell:
            values[comp] = value
    alerts = []
    comps = sorted(values)
    if comps:
        y0, m0 = (int(x) for x in comps[0].split("-"))
        y1, m1 = (int(x) for x in comps[-1].split("-"))
        missing = []
        y, m = y0, m0
        while (y, m) <= (y1, m1):
            if f"{y}-{m:02d}" not in values:
                missing.append(f"{m:02d}/{y}")
            y, m = (y + 1, 1) if m == 12 else (y, m + 1)
        if missing:
            alerts.append({"tipo": "faltando", "texto": f"{len(missing)} mês(es) sem valor no período: " + ", ".join(missing[:12])
                           + ("…" if len(missing) > 12 else "")})
        for i, c in enumerate(comps):
            near = [values[x] for x in comps[max(0, i - 3):i] + comps[i + 1:i + 4]]
            if len(near) >= 3:
                avg = sum(near) / len(near)
                if avg and (values[c] > avg * 2 or values[c] < avg / 2):
                    yy, mm = c.split("-")
                    years[int(yy)][int(mm)]["fora_do_padrao"] = True
                    alerts.append({"tipo": "padrao", "texto": f"{mm}/{yy}: R$ {values[c]} bem diferente dos meses vizinhos — confira a página."})
    today = timezone.localdate()
    for comp, cell in grid.items():
        yy, mm = comp.split("-")
        if cell and cell_value(cell)[1]:
            alerts.append({"tipo": "repetido", "texto": f"{mm}/{yy}: veio de {len(cell)} fichas diferentes — fica a primeira; retire as outras."})
        if (int(yy), int(mm)) > (today.year, today.month):
            alerts.append({"tipo": "padrao", "texto": f"{mm}/{yy}: mês no futuro — o ano foi lido errado; confira a página."})
    total = sum(values.values(), ZERO)
    return {"anos": [{"ano": y, "meses": [years[y].get(m) for m in range(1, 13)]} for y in sorted(years)],
            "meses": len(values), "total": str(total), "media_simples": str(q2(total / len(values))) if values else "0",
            "alertas": alerts}


# ------------------------------------------------------------------ checklist e arquivo
def files_index(job: ReadingJob) -> list[dict]:
    """Sumário do processo para o visualizador: cada arquivo com o total de páginas e os documentos reconhecidos na
    leitura (tipo e intervalo de páginas), para navegar pelo processo inteiro e pular direto para um documento."""
    out = []
    for rf in _files(job):
        docs = []
        for d in (rf.result or {}).get("documentos", []):
            ini = d.get("pagina_inicial") or 1
            docs.append({"tipo": d.get("tipo", "OUTRO"), "nome": d.get("tipo_display") or d.get("tipo", ""),
                         "de": ini, "ate": d.get("pagina_final") or ini})
        docs.sort(key=lambda x: x["de"])
        out.append({"id": str(rf.pk), "nome": rf.file_name, "paginas": rf.pages_total or len(rf.pages or []) or 1,
                    "documentos": docs})
    return out


def checklist(job: ReadingJob) -> dict:
    sel = job.selections or {}
    options = _options()
    from .rpps import legislacao_local

    from .ajuda import help_for, help_for_doc
    from .rpps import aviso_forma_admissao, forma_admissao_sugerida

    suggestions = {"ato.legislacao_local": legislacao_local(job.institution) or None,
                   # memorial: forma de ingresso pela data (antes do marco = nomeação direta; depois = concurso)
                   "vinculo.forma_admissao": forma_admissao_sugerida(job.institution, _val_of(sel, "vinculo.admissao")) or None,
                   # memorial: a data de validade é a data da publicação do ato ("Data da publicação")
                   "ato.vigencia": _val_of(sel, "ato.publicacao") or None,
                   "ato.classificacao_validade": "Data da publicação" if _val_of(sel, "ato.publicacao") else None}
    pensao = "pens" in plain(str((sel.get("processo.tipo") or {}).get("valor", "")))
    steps = []
    for n, title in STEPS.items():
        items = []
        for key, label, step, kind, query, prefer, required in CHECKLIST:
            if step != n:
                continue
            show, cond = conditional(key, sel)
            if not show:
                continue
            required = required or cond
            v = sel.get(key)
            done = bool(v) if kind != "salarios" else bool(sel.get("salarios"))
            items.append({"chave": key, "rotulo": label, "tipo": kind, "busca": query, "obrigatorio": required,
                          "preenchido": done, "dado": v if kind != "salarios" else None, "opcoes": options.get(key),
                          "sugestao": suggestions.get(key) if not done else None,
                          "aviso": (aviso_forma_admissao(job.institution, _val_of(sel, "vinculo.admissao"))
                                    if key == "vinculo.forma_admissao" else "") or None,
                          "ajuda": help_for(key, prefer)})
        if n == 7:
            found = {d.get("tipo") for rf in _files(job) for d in (rf.result or {}).get("documentos", [])}
            for n_doc, (label, kinds) in enumerate(DOCS):
                items.append({"chave": f"doc.{kinds[0]}" + (f".{n_doc}" if [k for _, k in DOCS].count(kinds) > 1 else ""), "rotulo": label, "tipo": "documento", "busca": "", "obrigatorio": False,
                              "preenchido": bool(found & set(kinds)), "dado": None, "ajuda": help_for_doc(label)})
        need = [i for i in items if i["obrigatorio"]]
        steps.append({"numero": n, "titulo": title, "itens": items, "feitos": sum(1 for i in items if i["preenchido"]),
                      "total": len(items), "completo": all(i["preenchido"] for i in need)})
    req = [i for s in steps for i in s["itens"] if i["obrigatorio"]]
    done = None
    if job.remessa_concluida_em:
        u = job.remessa_concluida_por
        done = {"em": job.remessa_concluida_em, "por": (u.get_full_name() or u.username) if u else ""}
    return {"passos": steps, "obrigatorios": len(req), "preenchidos": sum(1 for i in req if i["preenchido"]),
            "indice": indexed(job), "qualidade": quality(job), "concluida": done}


def salcontr(job: ReadingJob, organ_code: str = "", tipo_ato: int = 1, user=None, matricula: str = "",
             processo: str = "", only: set | None = None) -> tuple[str, str]:
    """SalContr.txt (leiaute da Deliberação 260) a partir da grade. Unidade gestora = código SIGFIS da instituição."""
    from apps.core.validators import only_digits

    sel = job.selections or {}
    grid = salary_grid(job)
    if not grid["meses"]:
        raise BusinessRuleError("A grade de salários está vazia: busque as linhas na ficha financeira.")
    ug, org = only_digits(job.institution.sigfis_code or ""), only_digits(organ_code or "")
    if not ug:
        raise BusinessRuleError("Cadastre o código SIGFIS da instituição (Administração › Instituição).")
    if not org:
        raise BusinessRuleError("Escolha o órgão (código SIGFIS) do servidor.")
    matricula = (matricula or "").strip() or (sel.get("vinculo.matricula") or {}).get("valor", "")
    processo = (processo or "").strip() or (sel.get("processo.numero") or {}).get("valor", "")
    if not matricula or not processo:
        raise BusinessRuleError("Informe a matrícula e o nº do processo na origem (ou escolha-os na busca, passo 1).")
    lines = []
    for comp, cell in sorted((sel.get("salarios") or {}).items()):
        if not cell:
            continue
        y, m = comp.split("-")
        if (int(y), int(m)) < (1994, 7):
            continue  # o FATIMA pede a partir de 07/1994
        if only is not None and f"{m}/{y}" not in only:
            continue  # regra anterior à reforma: só os 80% maiores (os usados na média)
        cents = int((cell_value(cell)[0] * 100).to_integral_value())
        line = (ug[:4].rjust(4) + org[:4].rjust(4) + str(matricula)[:10].ljust(10) + str(tipo_ato)[:1]
                + str(processo)[:20].ljust(20) + f"{int(m):02d}{y}" + "1" + str(cents).rjust(16, "0"))
        assert len(line) == 62
        lines.append(line)
    if not lines:
        raise BusinessRuleError("Não há salários a partir de 07/1994 na grade.")
    log_event("EXPORT", module=MODULE, obj=job, object_repr=f"{job} — SalContr.txt ({len(lines)} meses)")
    return "\r\n".join(lines) + "\r\n", f"SalContr_{re.sub(r'[^0-9A-Za-z]', '', str(matricula))}.txt"


# ------------------------------------------------------------------ só o arquivo de salários (fichas financeiras)
SALARY_LINE = re.compile(r"(desc\w*\.?\s+(de\s+)?previd|contrib\w*\.?\s+(prev|rpps|previd)|prev\w*\.?\s+mun|"
                         r"\bprevidencia\b|\bprev\.?\s+(social|propria|munic)|\bfundo\s+de\s+previd|\bipasb|\brpps\b)")
BASE_LINE = re.compile(r"\bbase\b.{0,20}(previd|contrib|rpps|prev)")
SKIP_LINE = re.compile(r"^\W*(total|liquido|soma)\b|patronal|aliquota|margem")


def _registration(job: ReadingJob) -> str:
    for rf, page, _ in _pages(job):
        for ln in page["linhas"][:30]:
            m = re.search(r"(?:servidor|matr\w*\.?)\s*:?\s*(\d[\d.\-/]{2,14}\d)", ln["texto"], re.I)
            if m:
                return m.group(1)
    return ""


@transaction.atomic
def auto_salaries(job: ReadingJob, replace: bool = False, user=None) -> dict:
    """Monta a grade lendo as fichas financeiras sozinho: em cada página, as linhas de BASE de contribuição (valor =
    base) ou, sem elas, as de DESCONTO previdenciário (valor ÷ alíquota da época). Linhas de total e patronal ficam
    fora. Devolve o que achou por página — página sem linha reconhecida fica para a busca manual."""
    job = ReadingJob.objects.select_for_update().get(pk=job.pk)
    _require_open(job)
    if replace:
        data = dict(job.selections or {})
        data["salarios"] = {}
        job.selections = data
        job.save(update_fields=["selections", "updated_at"])
    from .rpps import terms

    extra_base, extra_desc = terms(job.institution, "base"), terms(job.institution, "desconto")

    def is_base(low):
        return bool(BASE_LINE.search(low)) or any(t in low for t in extra_base)

    def is_desc(low):
        return bool(SALARY_LINE.search(low)) or any(t in low for t in extra_desc)

    def term_of(low, mode):
        for t in (extra_base if mode == "BASE" else extra_desc):
            if t in low:
                return t
        m = SALARY_LINE.search(low) if mode == "DESCONTO" else BASE_LINE.search(low)
        return m.group(0) if m else ("base" if mode == "BASE" else "previdencia")

    report, rows_base, rows_desc = [], [], []
    for rf, page, (dtype, _) in _pages(job):
        base, desc = [], []
        for i, ln in enumerate(page["linhas"]):
            low = plain(ln["texto"])
            if SKIP_LINE.search(low) or not MONEY.search(ln["texto"]):
                continue
            if is_base(low):
                base.append(i)
            elif is_desc(low):
                desc.append(i)
        chosen, mode = (base, "BASE") if base else (desc, "DESCONTO")
        if len(chosen) > 1 and (_month_columns(page, len(page["linhas"])) or _money_columns(page)):
            def months_of(i):
                low = plain(page["linhas"][i]["texto"])
                strong = bool(re.search(r"desc\w*\.?\s+(de\s+)?previd|contrib\w*\.?\s+(prev|rpps|previd)|\bbase\b", low)) \
                    or any(t in low for t in extra_base + extra_desc)
                return (strong, len(MONEY.findall(page["linhas"][i]["texto"])))
            chosen = [max(chosen, key=months_of)]
        if not chosen:
            if dtype in ("FICHA_FINANCEIRA", "HISTORICO_CONTRIBUICOES") or rf.file_name.lower().find("ficha") >= 0:
                report.append({"arquivo": rf.file_name, "pagina": page["n"], "situacao": "sem linha de previdência"})
            continue
        for i in chosen:
            low = plain(page["linhas"][i]["texto"])
            q = "base" if mode == "BASE" and BASE_LINE.search(low) else term_of(low, mode)
            (rows_base if mode == "BASE" else rows_desc).append({"arquivo": str(rf.pk), "pagina": page["n"], "linha": i, "busca": q})
        report.append({"arquivo": rf.file_name, "pagina": page["n"], "situacao": f"{len(chosen)} linha(s) de {'base' if mode == 'BASE' else 'desconto'}"})
    added, warnings = 0, []
    for rows, mode in ((rows_base, "BASE"), (rows_desc, "DESCONTO")):
        if rows:
            r = add_salary_rows(job, rows, mode, user)
            added += r["meses_incluidos"]
            warnings += r["avisos"]
    job.refresh_from_db()
    return {"meses_incluidos": added, "avisos": warnings[:60], "paginas": report, "grade": salary_grid(job),
            "matricula_sugerida": (job.selections or {}).get("vinculo.matricula", {}).get("valor") or _registration(job),
            "processo_sugerido": (job.selections or {}).get("processo.numero", {}).get("valor", "")}


# ------------------------------------------------------------------ todos os arquivos do "Importar Arquivos" do FATIMA
TOTAL_LINE = re.compile(r"^\W*(total|liquido|soma|base\s+de\s+calculo|bruto)\b")
CODE_PREFIX = re.compile(r"^\W*\d{1,5}\s*[-–.]?\s*")


def _rubric(line: str) -> tuple[str, Decimal] | None:
    """Linha de contracheque/memória -> (descrição, valor): o valor é o último número monetário da linha."""
    found = list(MONEY.finditer(line))
    if not found or TOTAL_LINE.search(plain(line)):
        return None
    name = CODE_PREFIX.sub("", line[:found[0].start()]).strip(" :-–.\t") or line[:found[0].start()].strip()
    name = re.sub(r"\s+\d+([.,]\d+)?\s*%?$", "", name).strip()  # referência (30, 20%) antes do valor
    return (name or "PARCELA")[:60], _money(found[-1].group(0)) or ZERO


def _period(line: str) -> tuple[date, date, int, str] | None:
    """Linha de CTC/averbação -> (início, fim, dias, natureza da Deliberação 260)."""
    dates = []
    for m in DATE.finditer(line):
        iso = _iso(int(m.group(1)), int(m.group(2)), int(m.group(3)))
        if iso:
            dates.append((m, date.fromisoformat(iso)))
    if len(dates) < 2:
        return None
    start, end = dates[0][1], dates[1][1]
    if end < start:
        return None
    rest = line[dates[1][0].end():]
    nums = [int(x.replace(".", "")) for x in re.findall(r"\b\d{1,2}\.?\d{3}\b|\b\d{1,5}\b", rest)]
    days = next((n for n in reversed(nums) if 0 < n <= (end - start).days + 1), (end - start).days + 1)
    low = plain(line)
    public = re.search(r"prefeitura|municip|estado|governo|publico|camara|tribunal|secretaria", low)
    if re.search(r"exercito|marinha|aeronautica|forcas armadas|militar", low):
        nature = "04"
    elif re.search(r"inss|rgps|privad|clt|empresa|ltda", low):
        nature = "02" if public else "01"
    else:
        nature = "03"
    return start, end, days, nature


def _val_of(sel, key):
    v = sel.get(key)
    return v.get("valor") if isinstance(v, dict) else None


def fatima_factor(plan: dict | None) -> Decimal | None:
    """Fator de proporcionalidade do FATIMA = valor dos proventos ÷ valor-base do cálculo × 100 (ex.: 1.925,55 ÷
    4.174,38 × 100 = 46,128 — o arquivo tem 3 casas).  Vazio quando os proventos são integrais (100%)."""
    if not plan or not plan.get("valor"):
        return None
    base = plan.get("media_usada") or plan.get("remuneracao")
    if not base or Decimal(base) <= 0:
        return None
    f = (Decimal(plan["valor"]) / Decimal(base) * 100).quantize(Decimal("0.001"), rounding=ROUND_HALF_UP)
    return f if f < 100 else None


def tce_files(job: ReadingJob, organ_code: str, matricula: str = "", processo: str = "") -> dict:
    """Arquivos do "Importar Arquivos" do FATIMA (leiaute da Deliberação 260, versão 2014) com o que foi escolhido na
    busca: SalContr (grade), UltRemun e Provento (linhas escolhidas), TempServAntes (CTC/averbação), mais um resumo do
    passo 1 (o FATIMA não importa as informações iniciais — são digitadas lá)."""
    from apps.concessao.del260 import AN, D, DEC3, N, V, _correlation
    from apps.core.validators import only_digits

    sel = job.selections or {}
    ug, org = only_digits(job.institution.sigfis_code or ""), only_digits(organ_code or "")
    matricula = (matricula or "").strip() or (sel.get("vinculo.matricula") or {}).get("valor", "")
    processo = (processo or "").strip() or (sel.get("processo.numero") or {}).get("valor", "")
    missing = [m for m, ok in (("código SIGFIS da instituição (Administração › Instituição)", ug), ("órgão (código SIGFIS)", org),
                                ("matrícula", matricula), ("nº do processo na origem", processo)) if not ok]
    if missing:
        raise BusinessRuleError("Falta para gerar os arquivos: " + ", ".join(missing) + ".")
    key = N(ug, 4) + N(org, 4) + AN(matricula, 10) + "1" + AN(processo, 20)
    files, warnings = {}, []
    plan = None
    if sel.get("salarios") and _val_of(sel, "ato.fundamentacao_fatima"):
        from .planilha import calculate

        try:
            plan = calculate(job)
        except BusinessRuleError as e:
            warnings.append(f"Planilha de proventos: {e}")
    if sel.get("salarios"):
        # TODOS os meses (100%), mesmo em regra de média dos 80% maiores: o FATIMA recebe a lista inteira e a média vai
        # no campo próprio do passo 4 (conferido numa importação real no TCE-RJ, dez/2026)
        files["SalContr.txt"] = [ln for ln in salcontr(job, org, matricula=matricula, processo=processo)[0].split("\r\n") if ln]
        if plan and plan.get("media_usada"):
            warnings.append(f"Passo 4: no campo Média digite a MÉDIA (R$ {plan['media_usada']}), não o total dos salários.")
    else:
        warnings.append("Sem salários de contribuição: SalContr.txt não gerado.")
    fund = str(_val_of(sel, "ato.fundamentacao") or _val_of(sel, "ato.fundamentacao_fatima") or "")
    factor = fatima_factor(plan)
    # Portaria "fechada": pela MÉDIA = "Parcela Única (MÉDIA)"; por INTEGRALIDADE = as parcelas da última remuneração
    integral = bool(plan and plan.get("valor") and not plan.get("media_usada") and plan.get("remuneracao"))
    prov_rows = sel.get("proventos.rubricas") or []
    single = len(prov_rows) <= 1 and all(re.search(r"PARCELA UNICA|PROVENTO", plain(r.get("trecho", "")).upper()) for r in prov_rows)
    if integral and single and sel.get("ultima.rubricas"):
        prov_rows = sel["ultima.rubricas"]
        warnings.append("Provento.txt: proventos por INTEGRALIDADE — parcelas discriminadas com as rubricas da última "
                        "remuneração; retire as que não integram a aposentadoria.")
    elif plan and plan.get("media_usada") and len(prov_rows) > 1:
        warnings.append("Provento.txt: proventos pela MÉDIA — o FATIMA pede uma única parcela \"Parcela Única (MÉDIA)\".")
    for item, name, size in (("ultima.rubricas", "UltRemun.txt", 191), ("proventos.rubricas", "Provento.txt", 196)):
        out = []
        for r in (prov_rows if item == "proventos.rubricas" else sel.get(item) or []):
            parsed = _rubric(r.get("trecho", ""))
            if not parsed:
                warnings.append(f"{name}: linha sem valor (ou de total) ignorada — {r.get('trecho', '')[:60]}")
                continue
            desc, value = parsed
            if name == "UltRemun.txt":
                line = key + AN(desc, 20) + AN("", 100) + AN(_correlation(desc), 10) + DEC3(None, 6) + V(value)
            else:
                line = key + AN(desc, 20) + AN(fund, 100) + AN(_correlation(desc), 10) + DEC3(factor, 5) + DEC3(None, 6) + V(value)
            assert len(line) == size
            out.append(line)
        if out:
            files[name] = out
            if name == "Provento.txt" and factor is not None:
                warnings.append(f"Provento.txt: fator de proporcionalidade {factor} (proventos ÷ base de cálculo × 100).")
            if name == "UltRemun.txt":
                warnings.append("UltRemun.txt: a fundamentação legal de cada parcela vai em branco — informe no FATIMA. "
                                "Parcela sem fundamentação nos documentos costuma ser a que NÃO vai para a aposentadoria: "
                                "leve à análise jurídica antes de preencher.")
        else:
            warnings.append(f"Sem linhas escolhidas para {name}.")
    periods = []
    for r in sel.get("tempo.certidoes") or []:
        p = _period(r.get("trecho", ""))
        if not p:
            warnings.append(f"TempServAntes.txt: período sem as duas datas ignorado — {r.get('trecho', '')[:60]}")
            continue
        start, end, days, nature = p
        line = key + D(start) + D(end) + AN(nature, 2) + N(days, 6) + "0"
        assert len(line) == 64
        periods.append(line)
    if periods:
        files["TempServAntes.txt"] = periods
    if plan:  # vínculo no órgão de origem, dividido na data de início do RPPS do ente
        after = []
        for per in plan["periodos"]:
            if not per["origem"].startswith("vínculo"):
                continue
            from .rpps import natureza

            nat = natureza(job.institution, "inss") if per["natureza"] == "INSS_ORIGEM" else natureza(job.institution, "rpps")
            a = date(*reversed([int(x) for x in per["inicio"].split("/")]))
            b = date(*reversed([int(x) for x in per["fim"].split("/")]))
            line = key + D(a) + D(b) + AN(nat, 2) + N(per["dias"], 6) + "0"
            assert len(line) == 64
            after.append(line)
        if after:
            files["TempServApos.txt"] = after
            warnings.append("TempServApos.txt: tempo no órgão de origem — antes do início do RPPS do ente como INSS, depois como RPPS "
                            "(códigos em Configuração do RPPS › Natureza do tempo).")
        warnings.append("TempServAntes.txt: confira a natureza de cada período (01 INSS privado, 02 INSS público, "
                        "03 RPPS de outro órgão, 04 Forças Armadas).")
    if (sel.get("acumulacao") or {}).get("valor") == "SIM":
        acc = []
        for r in sel.get("acumulacao.vinculos") or []:
            f = acumula_fields(r.get("trecho", ""))
            if not f:
                warnings.append(f"Acumula.txt: linha fora do formato órgão | matrícula | município | cargo ignorada — {r.get('trecho', '')[:60]}")
                continue
            line = key + AN(f["orgao"], 50) + AN(f["matricula"], 10) + AN(f["municipio"], 30) + AN(f["cargo"], 50)
            assert len(line) == 179
            acc.append(line)
        if acc:
            files["Acumula.txt"] = acc
        else:
            warnings.append("Acumulação: o servidor acumula cargo, mas o outro vínculo não foi informado (passo 6) — "
                            "Acumula.txt não gerado.")
    resumo = ["DADOS DO PASSO 1 (INFORMAÇÕES INICIAIS) — digitar na tela do FATIMA", "",
              "ATENÇÃO: a matrícula e o órgão do passo 1 têm de ser IGUAIS aos dos arquivos, senão o FATIMA recusa a",
              f"importação (matrícula não localizada): matrícula {matricula} · órgão SIGFIS {org} · processo {processo}.", ""]
    for keyname, label, *_ in CHECKLIST:
        v = sel.get(keyname)
        if isinstance(v, dict) and v.get("valor"):
            val = str(v["valor"])
            if re.fullmatch(r"\d{4}-\d{2}-\d{2}", val):
                val = "/".join(reversed(val.split("-")))
            elif re.fullmatch(r"\d{4}-\d{2}", val):
                val = f"{val[5:]}/{val[:4]}"
            src = "digitado" if v.get("digitado") else f"{v.get('arquivo_nome', '')} pág. {v.get('pagina', '')}"
            resumo.append(f"{label}: {val}   ({src})")
    if plan and plan.get("media_usada"):
        resumo.append(f"Média dos salários de contribuição (passo 4): {plan['media_usada']}")
    if factor is not None:
        resumo.append(f"Fator de proporcionalidade (passo 5): {factor}")
    texts = {n: "\r\n".join(lines) + "\r\n" for n, lines in files.items()}
    return {"arquivos": texts, "avisos": warnings, "resumo": "\r\n".join(resumo) + "\r\n",
            "contagem": {n: len(lines) for n, lines in files.items()}, "matricula": matricula, "processo": processo}


def _latin_text(text: str) -> bytes:
    """Texto de apoio (LEIA-ME, passo 1) em Latin-1 sem "?" no lugar de travessão, aspas curvas e setas."""
    for a, b in (("—", "-"), ("–", "-"), ("“", '"'), ("”", '"'), ("’", "'"), ("›", ">"),
                 ("→", "->")):
        text = text.replace(a, b)
    return text.encode("latin-1", "replace")


def tce_zip(job: ReadingJob, organ_code: str, matricula: str = "", processo: str = "") -> tuple[bytes, str]:
    import io
    import zipfile

    data = tce_files(job, organ_code, matricula, processo)
    if not data["arquivos"]:
        raise BusinessRuleError("Nenhum arquivo para gerar: escolha os salários, as rubricas ou os períodos na busca.")
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        for name, text in data["arquivos"].items():
            z.writestr(name, text.encode("latin-1", "replace"))
        z.writestr("Passo1_Informacoes_iniciais.txt", _latin_text(data["resumo"]))
        readme = ["ARQUIVOS PARA O FATIMA (TCE-RJ) — Mais > Importar Arquivos", "",
                  "Importe cada arquivo no tipo correspondente: SalContr = Salário Contribuição; UltRemun = Última Remuneração;",
                  "Provento = Proventos; TempServAntes e TempServApos = Tempo Serviço Contribuição; Acumula = Acumulação.",
                  "As informações iniciais (passo 1) não têm arquivo: digite-as no FATIMA com o Passo1_Informacoes_iniciais.txt.",
                  "", "Gerar não é enviar: confira cada arquivo antes de importar.", "", "AVISOS:"] + [f"- {w}" for w in data["avisos"]]
        z.writestr("LEIA-ME.txt", _latin_text("\r\n".join(readme)))
    log_event("EXPORT", module=MODULE, obj=job, object_repr=f"{job} — arquivos do FATIMA ({', '.join(data['arquivos'])})")
    ReadingJob.objects.filter(pk=job.pk).update(arquivos_gerados_em=timezone.now())
    return buf.getvalue(), f"FATIMA_{re.sub(r'[^0-9A-Za-z]', '', str(data['matricula']))}.zip"
