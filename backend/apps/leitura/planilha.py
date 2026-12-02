"""
Planilha de proventos da remessa do TCE (Deliberação 260 / FATIMA), calculada pela legislação a partir do que foi
escolhido na busca: salários (grade lida das fichas), fundamentação (lista do FATIMA), data de validade, nascimento,
sexo, ingresso, tempo (CTC + vínculo de origem) e última remuneração.

- Antes da reforma (regras da EC 41/EC 47/CF art. 40 com redação da EC 41): média dos 80% MAIORES salários atualizados.
- Depois da reforma (regras da EC 103 adotadas pelo ente): 100% da média; 60% + 2% por ano acima de 20 anos.
- Integralidade (EC 41 art. 6º, EC 47 art. 3º, EC 103 art. 4º/20 com ingresso até 2003, regras da EC 20/redação original):
  última remuneração do cargo efetivo.
A média reaproveita `previdencia.calculo.Averages` (piso do salário mínimo, fatores de atualização, decimais
desprezados no corte dos 80%). Nada é gravado sem a pessoa pedir ("Usar na remessa").
"""
import io
import re
from datetime import date, timedelta
from decimal import ROUND_HALF_UP, Decimal

from django.db import transaction
from django.utils import timezone

from apps.audit.services import log_event
from apps.core.exceptions import BusinessRuleError

from .models import ReadingJob

MODULE = "concessao.leitura"
ZERO = Decimal("0")
DAYS_YEAR = 365
INGRESSO_ATE_2003 = date(2003, 12, 31)

# Fundamentação constitucional (lista do FATIMA, versão 2026.11) -> forma de cálculo
# métodos: MEDIA80 · MEDIA80_PROP (tempo ÷ exigido) · MEDIA80_REDUTOR (EC 41 art. 2º) · INTEGRAL (última remuneração)
# · PROP_REM (remuneração × tempo ÷ exigido) · EC103_60 (60% + 2%/ano > 20) · EC103_ART4 · EC103_ART20 · DEF_TEMPO (100%)
# · DEF_IDADE (70% + 1%/12 meses) · COMPULSORIA (pela data da reforma) · COMPULSORIA_103 · MANUAL
FUNDAMENTACOES = [
    ("art. 40, § 1º, II, da CRFB/88 (redação EC 88/15) – compulsória", "COMPULSORIA"),
    ('art. 2º, I, da Emenda à Lei Orgânica 28/25 c/c art. 10, § 1º, I, "a" e "b", da EC 103/19', "EC103_60"),
    ("art. 2º, I, da Emenda à Lei Orgânica 28/25 c/c art. 10, § 1º, II, da EC 103/19", "COMPULSORIA_103"),
    ("art. 2º, I, da Emenda à Lei Orgânica 28/25 c/c art. 10, § 2º, II, da EC 103/19", "EC103_60"),
    ("art. 2º, I, da Emenda à Lei Orgânica 28/25 c/c art. 10, § 2º, III, da EC 103/19", "EC103_60"),
    ("art. 2º, II, da Emenda à Lei Orgânica 28/25 c/c art. 22, caput, da EC 103/19 e art. 3º, I, da LC 142/13", "DEF_TEMPO"),
    ("art. 2º, II, da Emenda à Lei Orgânica 28/25 c/c art. 22, caput, da EC 103/19 e art. 3º, II, da LC 142/13", "DEF_TEMPO"),
    ("art. 2º, II, da Emenda à Lei Orgânica 28/25 c/c art. 22, caput, da EC 103/19 e art. 3º, III, da LC 142/13", "DEF_TEMPO"),
    ("art. 2º, II, da Emenda à Lei Orgânica 28/25 c/c art. 22, caput, da EC 103/19 e art. 3º, IV, da LC 142/13", "DEF_IDADE"),
    ("art. 4º, I, da Emenda à Lei Orgânica 28/25 c/c art. 4º, § 6º, I e II, da EC 103/19", "EC103_ART4"),
    ("art. 4º, I, da Emenda à Lei Orgânica 28/25 c/c art. 4º, §§ 4º e 6º, I e II, da EC 103/19", "EC103_ART4_PROF"),
    ("art. 4º, II, da Emenda à Lei Orgânica 28/25 c/c art. 20, caput, da EC 103/19", "EC103_ART20"),
    ("art. 4º, II, da Emenda à Lei Orgânica 28/25 c/c art. 20, § 1º, da EC 103/19", "EC103_ART20"),
    ("art. 4º, III, da Emenda à Lei Orgânica 28/25 c/c art. 21, I, da EC 103/19 - exposição a agentes nocivos", "EC103_60"),
    ("art. 4º, III, da Emenda à Lei Orgânica 28/25 c/c art. 21, II, da EC 103/19 - exposição a agentes nocivos", "EC103_60"),
    ("art. 4º, III, da Emenda à Lei Orgânica 28/25 c/c art. 21, III, da EC 103/19 - exposição a agentes nocivos", "EC103_60"),
    ("art. 6º EC 41/03", "INTEGRAL"),
    ("art. 6º EC 41/03 c/c art. 40, § 5º da CRFB/88 – magistério", "INTEGRAL"),
    ("art. 3º EC 47/05", "INTEGRAL"),
    ("art. 40, § 1º, I, da CRFB/88 (redação EC 41/03) – invalidez", "MEDIA80_PROP"),
    ("art. 40, § 1º, I, da CRFB/88 (redação EC 41/03) c/c art. 6º-A da EC 41/03 (redação EC 70/12) – invalidez", "PROP_REM"),
    ("art. 40, § 1º, II, da CRFB/88 (redação EC 41/03) – compulsória", "MEDIA80_PROP"),
    ('art. 40, § 1º, III, "a", da CRFB/88 (redação EC 41/03) – voluntária integral', "MEDIA80"),
    ('art. 40, § 1º, III, "b", da CRFB/88 (redação EC 41/03) – voluntária proporcional por idade', "MEDIA80_PROP"),
    ('art. 40, § 1º, III, "a" c/c § 5º, da CRFB/88 (redação EC 41/03) – magistério', "MEDIA80"),
    ("art. 2º EC 41/03", "MEDIA80_REDUTOR"),
    ("art. 2º, § 4º EC 41/03 – magistério", "MEDIA80_REDUTOR"),
    ("art. 40, § 4º, I da CRFB/1988 (redação EC 47/05) - portador de deficiência", "MEDIA80"),
    ("art. 40, § 4º, III da CRFB/88 (redação EC 47/05) c/c Súmula Vinculante nº 33 - agentes nocivos", "MEDIA80"),
    ("art. 40, § 1º, I, da CRFB/88 (redação EC 20/98) – invalidez", "PROP_REM"),
    ("art. 40, § 1º, II, da CRFB/88 (redação EC 20/98) - compulsória", "PROP_REM"),
    ('art. 40, § 1º, III, "a", da CRFB/88 (redação EC 20/98)', "INTEGRAL"),
    ('art. 40, § 1º, III, "a" c/c § 5º, da CRFB/88 (redação EC 20/98) – magistério', "INTEGRAL"),
    ('art. 40, § 1º, III, "b", da CRFB/88 (redação EC 20/98) - voluntária proporcional por idade', "PROP_REM"),
    ("art. 8º, caput, EC 20/98", "INTEGRAL"),
    ("art. 8º, § 1º, EC 20/98", "PROP_REM"),
    ("art. 8º, caput, § 4º, EC 20/98", "INTEGRAL"),
    ("art. 40, I, da CRFB/88 (redação original) – invalidez", "PROP_REM"),
    ("art. 40, II, da CRFB/88 (redação original) – compulsória", "PROP_REM"),
    ('art. 40, III, "a", da CRFB/88 (redação original)', "INTEGRAL"),
    ('art. 40, III, "b", da CRFB/88 (redação original)', "INTEGRAL"),
    ('art. 40, III, "c", da CRFB/88 (redação original)', "PROP_REM"),
    ('art. 40, III, "d", da CRFB/88 (redação original)', "PROP_REM"),
    ("Regra anterior à CRFB/88", "MANUAL"),
]
METHOD = dict(FUNDAMENTACOES)
ANTES_DA_REFORMA = {"MEDIA80", "MEDIA80_PROP", "MEDIA80_REDUTOR"}  # média dos 80% maiores
EXPLICA = {
    "MEDIA80": "Média aritmética dos 80% maiores salários de contribuição atualizados (Lei 10.887/2004, art. 1º) — regra anterior à reforma.",
    "MEDIA80_PROP": "Média dos 80% maiores × tempo de contribuição ÷ tempo exigido (35 anos homem / 30 mulher) — proporcional.",
    "MEDIA80_REDUTOR": "Média dos 80% maiores com redutor por ano antecipado (EC 41, art. 2º, § 1º: 3,5% até 2005, 5% depois).",
    "INTEGRAL": "Integralidade: última remuneração do cargo efetivo (com paridade).",
    "PROP_REM": "Proporcional à remuneração do cargo efetivo: tempo de contribuição ÷ tempo exigido.",
    "EC103_60": "60% da média (100% dos salários) + 2% por ano de contribuição acima de 20 anos (EC 103, art. 26, § 2º).",
    "EC103_ART4": "Integralidade se ingressou até 31/12/2003 e tem 62 (mulher) / 65 (homem) anos; senão 60% + 2% da média (EC 103, art. 4º, § 6º).",
    "EC103_ART4_PROF": "Professor: integralidade se ingressou até 31/12/2003 e tem 57 (mulher) / 60 (homem) anos; senão 60% + 2% da média.",
    "EC103_ART20": "Integralidade se ingressou até 31/12/2003; senão 100% da média (EC 103, art. 20, § 2º).",
    "DEF_TEMPO": "100% da média (LC 142/2013, art. 8º, I).",
    "DEF_IDADE": "70% da média + 1% a cada 12 meses de contribuição, até 100% (LC 142/2013, art. 8º, II).",
    "COMPULSORIA": "Compulsória: antes da reforma, média dos 80% × tempo ÷ exigido; depois, (60% + 2%) da média × tempo ÷ 20 anos.",
    "COMPULSORIA_103": "Compulsória (EC 103, art. 26, § 4º): (60% + 2% por ano acima de 20) da média × tempo ÷ 20 anos (até 1).",
    "MANUAL": "Regra sem cálculo automático: informe o valor da portaria.",
}


def q2(v) -> Decimal:
    return Decimal(v).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def _date(v) -> date | None:
    try:
        return date.fromisoformat(str(v)[:10]) if v else None
    except ValueError:
        return None


def _val(sel, key):
    v = sel.get(key)
    return v.get("valor") if isinstance(v, dict) else None


def reform_date(institution) -> date | None:
    from apps.institutions.services import get_parameter

    v = get_parameter(institution, "previdencia.vigencia_reforma_local")
    return _date(v)


def rpps_start(institution) -> date | None:
    """Data em que o RPPS do ente passou a valer (antes disso o tempo no próprio órgão é INSS Órgão de Origem)."""
    from apps.institutions.services import get_parameter

    return _date(get_parameter(institution, "previdencia.inicio_rpps"))


def time_periods(job: ReadingJob, base: date | None) -> dict:
    """Tempo de contribuição: CTC/averbação escolhidas + vínculo de origem (do ingresso à data-base), este dividido na
    data de início do RPPS do ente (antes = INSS Órgão de Origem; depois = RPPS Órgão de Origem)."""
    from .busca import _period

    sel = job.selections or {}
    out, warnings = [], []
    for r in sel.get("tempo.certidoes") or []:
        p = _period(r.get("trecho", ""))
        if p:
            out.append({"inicio": p[0], "fim": p[1], "dias": p[2], "natureza": p[3], "origem": "CTC/averbação"})
    ingresso = _date(_val(sel, "vinculo.admissao"))
    if ingresso and base and base >= ingresso:
        cut = rpps_start(job.institution)
        if cut is None:
            warnings.append("Sem a data de início do RPPS do ente (Parâmetros › previdencia.inicio_rpps): todo o tempo no órgão foi "
                            "considerado RPPS Órgão de Origem.")
        if cut and ingresso < cut <= base:
            out.append({"inicio": ingresso, "fim": cut - timedelta(days=1), "dias": (cut - ingresso).days,
                        "natureza": "INSS_ORIGEM", "origem": "vínculo (antes do RPPS)"})
            out.append({"inicio": cut, "fim": base, "dias": (base - cut).days + 1, "natureza": "05", "origem": "vínculo (RPPS)"})
        else:
            nat = "INSS_ORIGEM" if cut and base < cut else "05"
            out.append({"inicio": ingresso, "fim": base, "dias": (base - ingresso).days + 1, "natureza": nat, "origem": "vínculo"})
    elif not ingresso:
        warnings.append("Sem a data de ingresso no cargo (passo 1): o tempo no órgão de origem não entrou.")
    return {"periodos": out, "dias": sum(p["dias"] for p in out), "avisos": warnings}


def _last_remuneration(sel) -> Decimal | None:
    from .busca import _rubric

    total = ZERO
    for r in sel.get("ultima.rubricas") or []:
        parsed = _rubric(r.get("trecho", ""))
        if parsed:
            total += parsed[1]
    return q2(total) if total else None


def calculate(job: ReadingJob, fundamentacao: str = "") -> dict:
    """Planilha de proventos: média pela legislação + proventos pela forma de cálculo da fundamentação escolhida."""
    from apps.previdencia.calculo import Averages, salario_minimo

    from .busca import cell_value

    sel = job.selections or {}
    fund = fundamentacao or _val(sel, "ato.fundamentacao_fatima") or ""
    method = METHOD.get(fund)
    if not method:
        raise BusinessRuleError("Escolha a fundamentação constitucional da concessão (lista do FATIMA) no passo 1.")
    validade = _date(_val(sel, "ato.vigencia")) or _date(_val(sel, "ato.data"))
    base = (validade - timedelta(days=1)) if validade else _date(_val(sel, "requerimento.data"))
    if not base:
        raise BusinessRuleError("Escolha a data de validade (início dos efeitos) ou a data do requerimento no passo 1.")
    reform = reform_date(job.institution)
    warnings = []
    if method == "COMPULSORIA":
        method = "COMPULSORIA_103" if (reform and validade and validade >= reform) else "MEDIA80_PROP"
        if not reform:
            warnings.append("RPPS sem data da reforma cadastrada (previdencia.vigencia_reforma_local): compulsória pela regra anterior.")
    if reform and method in ANTES_DA_REFORMA and base >= reform:
        warnings.append(f"Regra anterior à reforma com data-base {base:%d/%m/%Y}, depois da reforma local ({reform:%d/%m/%Y}): "
                        "só vale com direito adquirido (requisitos cumpridos antes). O tempo e a idade são apurados até a véspera da reforma.")
    grid = {}
    for comp, cell in (sel.get("salarios") or {}).items():
        if cell:
            y, m = comp.split("-")
            grid[date(int(y), int(m), 1)] = cell_value(cell)[0]
    avg = Averages(None, base, monthly_rpps=grid, institution=job.institution)
    warnings += avg.warnings
    tempo = time_periods(job, base)
    warnings += tempo["avisos"]
    days = tempo["dias"]
    years = Decimal(days // DAYS_YEAR)
    sex = (_val(sel, "servidor.sexo") or "").upper()
    female = sex.startswith("F")
    if not sex:
        warnings.append("Sexo não informado (passo 1): tempo exigido considerado o do homem.")
    birth = _date(_val(sel, "servidor.nascimento"))
    ingresso = _date(_val(sel, "vinculo.admissao"))
    remuneration = _last_remuneration(sel)
    required = (30 if female else 35) * DAYS_YEAR

    def age(on):
        return on.year - birth.year - ((on.month, on.day) < (birth.month, birth.day)) if birth else 0

    def frac(req):
        return min(Decimal(1), Decimal(days) / Decimal(req)).quantize(Decimal("0.0001"), ROUND_HALF_UP) if days else None

    def cap(v):
        if v is not None and remuneration and v > remuneration:
            warnings.append("Proventos limitados à remuneração do cargo efetivo (CF, art. 40, § 2º).")
            return remuneration
        return v

    pct60 = min(Decimal(100), Decimal(60) + Decimal(2) * max(ZERO, years - 20))
    media = avg.media80 if method in ANTES_DA_REFORMA else avg.media100
    value, fraction, percent, how = None, None, None, EXPLICA.get(method, "")
    early = bool(ingresso and ingresso <= INGRESSO_ATE_2003)
    if method == "MEDIA80":
        value = cap(avg.media80)
    elif method == "MEDIA80_PROP":
        fraction = frac(required)
        value = q2(cap(avg.media80) * fraction) if avg.media80 and fraction is not None else None
    elif method == "MEDIA80_REDUTOR":
        ref = 55 if female else 60
        anticip = max(0, ref - age(base)) if birth else 0
        per = Decimal("3.5") if base <= date(2005, 12, 31) else Decimal(5)
        percent = Decimal(100) - per * anticip
        value = q2(cap(avg.media80) * percent / 100) if avg.media80 else None
        if not birth:
            warnings.append("Sem data de nascimento: redutor não aplicado.")
    elif method == "INTEGRAL":
        value, media = remuneration, None
        if not remuneration:
            warnings.append("Integralidade: escolha as rubricas da última remuneração na atividade (passo 3).")
    elif method == "PROP_REM":
        fraction = frac(required)
        value = q2(remuneration * fraction) if remuneration and fraction is not None else None
        media = None
        warnings.append("Regra proporcional à remuneração: confira a proporcionalidade com a portaria (invalidez por acidente ou "
                        "moléstia grave é integral).")
    elif method in ("EC103_60", "COMPULSORIA_103"):
        percent = pct60
        value = q2(cap(avg.media100) * percent / 100) if avg.media100 else None
        if method == "COMPULSORIA_103" and value is not None:
            fraction = frac(20 * DAYS_YEAR)
            value = q2(value * fraction)
    elif method in ("EC103_ART4", "EC103_ART4_PROF"):
        need = (62 if female else 65) if method == "EC103_ART4" else (57 if female else 60)
        if early and birth and age(base) >= need:
            value, media, how = remuneration, None, f"Integralidade (ingresso até 31/12/2003 e {need} anos) — EC 103, art. 4º, § 6º, I."
        else:
            percent = pct60
            value = q2(cap(avg.media100) * percent / 100) if avg.media100 else None
    elif method == "EC103_ART20":
        if early:
            value, media, how = remuneration, None, "Integralidade (ingresso até 31/12/2003) — EC 103, art. 20, § 2º, I."
        else:
            value = cap(avg.media100)
    elif method == "DEF_TEMPO":
        value = cap(avg.media100)
    elif method == "DEF_IDADE":
        percent = min(Decimal(100), Decimal(70) + Decimal(days // DAYS_YEAR))
        value = q2(cap(avg.media100) * percent / 100) if avg.media100 else None
    else:
        warnings.append("Regra sem cálculo automático: use o valor da portaria.")
    floor = salario_minimo(job.institution, base)
    if value is not None and floor and value < floor:
        value = floor
        warnings.append("Proventos elevados ao salário mínimo (CF, art. 40, § 2º).")
    if media is not None and avg.pendencias:
        warnings += avg.pendencias
    n80 = avg.memoria.get("competencias_80") if hasattr(avg, "memoria") else 0
    used = set()
    if method in ANTES_DA_REFORMA and avg.rows:
        top = sorted(avg.rows, key=lambda r: r["atualizado"], reverse=True)[:n80]
        used = {r["competencia"] for r in top}
    rows = [{"competencia": f"{r['competencia']:%m/%Y}", "valor": str(r["valor"]), "limitado": str(r["limitado"]),
             "fator": str(r["fator"]) if r["fator"] is not None else "", "atualizado": str(r["atualizado"]),
             "usado": (r["competencia"] in used) if used else True} for r in avg.rows]
    out = {"fundamentacao": fund, "metodo": method, "forma": how, "data_base": base.isoformat(),
            "reforma": reform.isoformat() if reform else None, "antes_da_reforma": method in ANTES_DA_REFORMA,
            "competencias": avg.months, "competencias_media": n80 if method in ANTES_DA_REFORMA else avg.months,
            "tabela_fatores": avg.memoria.get("tabela_fatores", "") if hasattr(avg, "memoria") else "",
            "media80": str(avg.media80) if avg.media80 is not None else None,
            "media100": str(avg.media100) if avg.media100 is not None else None,
            "media_usada": str(media) if media is not None else None,
            "tempo_dias": days, "tempo_anos": int(years), "periodos": [
                {**p, "inicio": f"{p['inicio']:%d/%m/%Y}", "fim": f"{p['fim']:%d/%m/%Y}"} for p in tempo["periodos"]],
            "remuneracao": str(remuneration) if remuneration is not None else None,
            "percentual": str(percent) if percent is not None else None,
            "fracao": str(fraction) if fraction is not None else None,
            "valor": str(value) if value is not None else None, "avisos": list(dict.fromkeys(warnings)), "salarios": rows}
    from .busca import fatima_factor

    f = fatima_factor(out)  # FATIMA: proventos ÷ base de cálculo × 100 (vazio = integral)
    out["fator_fatima"] = str(f) if f is not None else None
    return out


@transaction.atomic
def apply(job: ReadingJob, fundamentacao: str, user) -> dict:
    """Leva a planilha para a remessa: média (passo 4), valor dos proventos e PARCELA ÚNICA (passo 5) — só quando a
    forma é a média (portaria "fechada", sem quadro de rubricas). Fica marcado como "planilha"."""
    from .busca import _require_open, checklist

    job = ReadingJob.objects.select_for_update().get(pk=job.pk)
    _require_open(job)
    r = calculate(job, fundamentacao)
    if not r["valor"]:
        raise BusinessRuleError("A planilha não chegou a um valor: veja os avisos.")
    src = {"arquivo": "", "arquivo_nome": "planilha de proventos", "pagina": None, "linha": None, "caixa": None, "trecho": "",
           "digitado": True, "planilha": True, "em": timezone.now().isoformat(), "por": (user.get_full_name() or user.username) if user else ""}
    data = dict(job.selections or {})
    if r["media_usada"]:
        data["calculo.media"] = {**src, "valor": r["media_usada"], "texto": f"média {'80% maiores' if r['antes_da_reforma'] else '100%'}"}
    data["proventos.valor"] = {**src, "valor": r["valor"], "texto": r["forma"][:200]}
    if r["media_usada"] and not data.get("proventos.rubricas"):
        brl = f"{Decimal(r['valor']):,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")
        data["proventos.rubricas"] = [{**src, "trecho": f"PARCELA UNICA (MEDIA) {brl}", "valores": [brl]}]
    if not _val(data, "ato.fundamentacao_fatima"):
        data["ato.fundamentacao_fatima"] = {**src, "valor": fundamentacao, "texto": fundamentacao}
    job.selections = data
    job.save(update_fields=["selections", "updated_at"])
    log_event("UPDATE", module=MODULE, obj=job, object_repr=f"{job} — planilha de proventos aplicada",
              extra={"metodo": r["metodo"], "valor": r["valor"], "media": r["media_usada"]})
    return {"planilha": r, "checklist": checklist(job)}


def pdf(job: ReadingJob, fundamentacao: str = "") -> bytes:
    """Planilha de proventos em PDF (memória de cálculo para conferência e para juntar ao processo)."""
    import pymupdf

    r = calculate(job, fundamentacao)
    sel = job.selections or {}
    doc = pymupdf.open()
    W, H, M = 595, 842, 36
    page, y = None, 0

    def new():
        nonlocal page, y
        page = doc.new_page(width=W, height=H)
        page.insert_text((M, 40), job.institution.name[:90], fontsize=10, fontname="hebo")
        page.insert_text((M, 56), "PLANILHA DE PROVENTOS - Deliberacao TCE-RJ 260 (conferencia)", fontsize=11, fontname="hebo")
        page.insert_text((M, H - 20), f"Gerada em {timezone.localtime():%d/%m/%Y %H:%M} - pagina {doc.page_count}", fontsize=7)
        y = 74

    def line(text, size=8.5, bold=False, gap=None):
        nonlocal y
        if page is None or y > H - 40:
            new()
        page.insert_text((M, y), _ascii(text)[:120], fontsize=size, fontname="hebo" if bold else "helv")
        y += gap or size + 4

    def money(v):
        return f"{Decimal(v):,.2f}".replace(",", "X").replace(".", ",").replace("X", ".") if v not in (None, "") else "-"

    new()
    for label, key in (("Servidor", "servidor.nome"), ("CPF", "servidor.cpf"), ("Matricula", "vinculo.matricula"),
                       ("Cargo", "vinculo.cargo"), ("Processo", "processo.numero"), ("Ato", "ato.numero")):
        v = _val(sel, key)
        if v:
            line(f"{label}: {v}")
    line(f"Fundamentacao: {r['fundamentacao']}", bold=True)
    line(f"Forma de calculo: {r['forma']}")
    line(f"Data-base: {date.fromisoformat(r['data_base']):%d/%m/%Y}" + (f"   Reforma local: {date.fromisoformat(r['reforma']):%d/%m/%Y}" if r["reforma"] else ""))
    line(f"Tempo de contribuicao: {r['tempo_dias']} dias ({r['tempo_anos']} anos)", gap=16)
    line("RESULTADO", bold=True, size=9.5)
    line(f"Salarios de contribuicao: {r['competencias']}   usados na media: {r['competencias_media']}"
         + (f"   tabela de fatores: {r['tabela_fatores']}" if r["tabela_fatores"] else "   (sem tabela de fatores: valores nominais)"))
    line(f"Media dos 80% maiores: R$ {money(r['media80'])}   Media de 100%: R$ {money(r['media100'])}")
    line(f"Remuneracao do cargo efetivo (ultima): R$ {money(r['remuneracao'])}")
    if r["percentual"]:
        line(f"Percentual: {r['percentual']}%")
    if r["fracao"]:
        line(f"Proporcionalidade: {r['fracao']}")
    if r.get("fator_fatima"):
        line(f"Fator de proporcionalidade (FATIMA, passo 5): {r['fator_fatima']} = proventos / base de calculo x 100")
    line(f"VALOR DOS PROVENTOS: R$ {money(r['valor'])}", bold=True, size=10.5, gap=18)
    for w in r["avisos"]:
        line(f"Aviso: {w}", size=7.5)
    if r["periodos"]:
        y += 4
        line("TEMPO DE CONTRIBUICAO", bold=True, size=9.5)
        for p in r["periodos"]:
            line(f"{p['inicio']} a {p['fim']}   {p['dias']} dias   natureza {p['natureza']}   ({p['origem']})", size=8)
    y += 4
    line("SALARIOS DE CONTRIBUICAO (* = entre os 80% maiores)" if r["antes_da_reforma"] else "SALARIOS DE CONTRIBUICAO", bold=True, size=9.5)
    line("Competencia      Valor          Limitado       Fator          Atualizado", size=7.5, bold=True)
    for s in r["salarios"]:
        mark = "*" if r["antes_da_reforma"] and s["usado"] else " "
        line(f"{s['competencia']} {mark}   {money(s['valor']):>14}  {money(s['limitado']):>14}  {s['fator'] or '-':>12}  {money(s['atualizado']):>14}",
             size=7.5, gap=10)
    out = doc.tobytes(garbage=3, deflate=True)
    doc.close()
    return out


def _ascii(s: str) -> str:
    """Fonte base14 do PDF: troca o que ela não tem (travessão, aspas curvas, §, º)."""
    s = (s or "").replace("–", "-").replace("—", "-").replace("“", '"').replace("”", '"').replace("’", "'")
    return re.sub(r"[^\x00-\xff]", "?", s)
