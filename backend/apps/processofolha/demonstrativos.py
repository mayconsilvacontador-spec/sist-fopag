"""Demonstrativos em PDF da folha do processo, tirados do que foi calculado (nada é recalculado aqui)."""
from collections import OrderedDict, defaultdict
from decimal import Decimal

import fitz
from django.utils import timezone

from apps.folha.relatorio_folha import _money, _safe

from . import services

ZERO = Decimal("0")
KINDS = OrderedDict([
    ("sintetica", "Folha sintética (por rubrica)"), ("analitica", "Folha analítica"),
    ("previdenciario", "Demonstrativo previdenciário"), ("irrf", "Demonstrativo de IRRF"),
    ("consignacoes", "Demonstrativo de consignações"), ("movimentacoes", "Relatório de movimentações"),
    ("bancaria", "Relação bancária para pagamento"),
])
PAGE_W, PAGE_H, MARGIN = 595, 842, 32


class _Doc:
    def __init__(self, pp, title):
        self.doc, self.pp, self.title = fitz.open(), pp, title
        self.y = 0
        self.page = None
        self.cols = None
        self._new_page()

    def _new_page(self):
        self.page = self.doc.new_page(width=PAGE_W, height=PAGE_H)
        pp, run = self.pp, self.pp.run
        self.page.insert_text((MARGIN, 34), _safe(pp.institution.name)[:90], fontsize=10, fontname="hebo")
        self.page.insert_text((MARGIN, 48), _safe(self.title), fontsize=11, fontname="hebo")
        v = services.current_version(run) if run else None
        info = f"Processo {pp.process.code} | {pp.get_modality_display()} {pp.month:02d}/{pp.year} | {pp.get_category_display()}"
        where = pp.organ.name if pp.organ_id else (pp.payroll_group.name if pp.payroll_group_id else "")
        self.page.insert_text((MARGIN, 60), _safe(f"{info} | {where}")[:120], fontsize=7.5)
        foot = f"Versão {v.number} do cálculo | hash {v.values_hash[:16]}" if v else "Sem cálculo"
        self.page.insert_text((MARGIN, 72), _safe(f"{foot} | {(pp.fund_source or '')}")[:120], fontsize=7.5)
        self.page.insert_text((MARGIN, PAGE_H - 18), _safe(f"Emitido em {timezone.localtime():%d/%m/%Y %H:%M} | página {self.doc.page_count}"), fontsize=7)
        self.y = 88
        if self.cols:
            self.header()

    def need(self, h=12):
        if self.y + h > PAGE_H - 30:
            self._new_page()

    def heading(self, text):
        self.need(26)
        self.y += 8
        self.page.insert_text((MARGIN, self.y), _safe(text)[:110], fontsize=9, fontname="hebo")
        self.y += 6

    def text(self, text, size=8):
        words, line = _safe(text).split(), ""
        for w in words:
            if fitz.get_text_length(line + " " + w, fontsize=size) > PAGE_W - 2 * MARGIN:
                self.need()
                self.page.insert_text((MARGIN, self.y + 8), line, fontsize=size)
                self.y += size + 3
                line = w
            else:
                line = f"{line} {w}".strip()
        if line:
            self.need()
            self.page.insert_text((MARGIN, self.y + 8), line, fontsize=size)
            self.y += size + 3

    def columns(self, cols):
        """cols = [(título, largura, 'l'|'r')]; as larguras somam até 531."""
        self.cols = cols
        self.header()

    def header(self):
        self.need(16)
        self.page.draw_rect(fitz.Rect(MARGIN, self.y, PAGE_W - MARGIN, self.y + 12), color=None, fill=(0.92, 0.92, 0.92))
        self._cells([c[0] for c in self.cols], bold=True)

    def _cells(self, cells, bold=False):
        x = MARGIN
        font = "hebo" if bold else "helv"
        for (_, w, align), value in zip(self.cols, cells):
            value = _safe(str(value if value is not None else ""))
            while value and fitz.get_text_length(value, fontsize=7.5, fontname=font) > w - 3:
                value = value[:-1]
            off = 1 if align == "l" else w - 2 - fitz.get_text_length(value, fontsize=7.5, fontname=font)
            self.page.insert_text((x + off, self.y + 9), value, fontsize=7.5, fontname=font)
            x += w
        self.y += 12

    def row(self, cells, bold=False):
        self.need()
        self._cells(cells, bold)

    def done(self) -> bytes:
        data = self.doc.tobytes(garbage=3, deflate=True)
        self.doc.close()
        return data


def _rubrics(slips):
    acc: dict = OrderedDict()
    for s in slips:
        for it in s["itens"]:
            a = acc.setdefault((it["tipo"], it["codigo"], it["nome"].split(" — ")[0]), {"n": 0, "v": ZERO})
            a["n"] += 1
            a["v"] += it["valor"]
    order = {"PROVENTO": 0, "DESCONTO": 1}
    return sorted(acc.items(), key=lambda kv: (order.get(kv[0][0], 2), kv[0][1]))


def _totals(slips):
    return (sum((s["bruto"] for s in slips), ZERO), sum((s["descontos"] for s in slips), ZERO), sum((s["liquido"] for s in slips), ZERO))


def _sintetica(d, slips):
    d.columns([("Tipo", 60, "l"), ("Código", 45, "l"), ("Rubrica", 286, "l"), ("Qtde.", 40, "r"), ("Valor", 100, "r")])
    for (kind, code, name), a in _rubrics(slips):
        d.row([kind.title(), code, name, a["n"], _money(a["v"])])
    g, x, n = _totals(slips)
    d.row(["", "", f"{len(slips)} beneficiário(s) | Proventos", "", _money(g)], bold=True)
    d.row(["", "", "Descontos", "", _money(x)], bold=True)
    d.row(["", "", "Líquido", "", _money(n)], bold=True)


def _analitica(d, slips):
    d.columns([("Código", 45, "l"), ("Rubrica", 270, "l"), ("Referência", 66, "l"), ("Proventos", 75, "r"), ("Descontos", 75, "r")])
    for s in slips:
        d.need(40)
        d.row(["", f"{s['matricula']} - {s['nome']} ({s['detalhe']})", "", "", ""], bold=True)
        for it in sorted(s["itens"], key=lambda i: (i["tipo"] != "PROVENTO", i["codigo"])):
            if it["tipo"] == "PROVENTO":
                d.row([it["codigo"], it["nome"], it["referencia"], _money(it["valor"]), ""])
            elif it["tipo"] == "DESCONTO":
                d.row([it["codigo"], it["nome"], it["referencia"], "", _money(it["valor"])])
        d.row(["", f"Líquido: {_money(s['liquido'])}", "", _money(s["bruto"]), _money(s["descontos"])], bold=True)
    g, x, n = _totals(slips)
    d.row(["", f"TOTAL ({len(slips)}) - Líquido {_money(n)}", "", _money(g), _money(x)], bold=True)


def _by_calc(slips, group):
    rows = []
    for s in slips:
        v = sum((i["valor"] for i in s["itens"] if services._charges_group(i) == group), ZERO)
        if v:
            rows.append((s, v))
    return rows


def _previdenciario(d, slips):
    d.columns([("Matrícula", 60, "l"), ("Nome", 231, "l"), ("Base", 80, "r"), ("Contribuição", 80, "r"), ("Patronal", 80, "r")])
    base = c = p = ZERO
    for s in slips:
        v = sum((i["valor"] for i in s["itens"] if services._charges_group(i) == "PREVIDENCIA"), ZERO)
        if not (v or s["base_prev"]):
            continue
        d.row([s["matricula"], s["nome"], _money(s["base_prev"]), _money(v), _money(s["patronal"])])
        base, c, p = base + s["base_prev"], c + v, p + s["patronal"]
    d.row(["", "TOTAL", _money(base), _money(c), _money(p)], bold=True)


def _irrf(d, slips):
    d.columns([("Matrícula", 60, "l"), ("Nome", 291, "l"), ("Base de cálculo", 90, "r"), ("IRRF", 90, "r")])
    b = t = ZERO
    for s, v in _by_calc(slips, "IRRF"):
        d.row([s["matricula"], s["nome"], _money(s["base_ir"]), _money(v)])
        b, t = b + s["base_ir"], t + v
    d.row(["", "TOTAL", _money(b), _money(t)], bold=True)


def _consignacoes(d, slips):
    acc = defaultdict(list)
    for s in slips:
        for i in s["itens"]:
            if services._charges_group(i) == "CONSIGNACOES":
                acc[(i["codigo"], i["nome"])].append((s, i))
    d.columns([("Matrícula", 60, "l"), ("Nome", 271, "l"), ("Referência", 100, "l"), ("Valor", 100, "r")])
    grand = ZERO
    for (code, name), rows in sorted(acc.items()):
        d.row(["", f"{code} - {name}", "", ""], bold=True)
        sub = ZERO
        for s, i in rows:
            d.row([s["matricula"], s["nome"], i["referencia"], _money(i["valor"])])
            sub += i["valor"]
        d.row(["", "Subtotal", "", _money(sub)], bold=True)
        grand += sub
    d.row(["", "TOTAL", "", _money(grand)], bold=True)


def previous_run(run):
    """Folha mensal anterior da mesma massa/órgão, para ver quem entrou, quem saiu e o que mudou."""
    if services.is_active(run):
        from apps.pessoal.models import ActiveRun

        return (ActiveRun.objects.filter(institution=run.institution, organ=run.organ, kind="MENSAL")
                .filter(year__lte=run.year).exclude(pk=run.pk).exclude(year=run.year, month__gte=run.month)
                .exclude(status="ABERTA").order_by("-year", "-month").first())
    from apps.folha.models import PayrollRun

    c = run.competence
    return (PayrollRun.objects.filter(payroll_group=run.payroll_group, kind="MENSAL", competence__year__lte=c.year).exclude(pk=run.pk)
            .exclude(competence__year=c.year, competence__month__gte=c.month).exclude(status="ABERTA")
            .order_by("-competence__year", "-competence__month").first())


def movements(run) -> dict:
    cur = {s["chave"]: s for s in services.slips(run)}
    if run.kind == "SUPLEMENTAR":
        return {"anterior": "", "incluidos": [{"nome": s["nome"], "matricula": s["matricula"], "liquido": str(s["liquido"])} for s in cur.values()],
                "excluidos": [], "alterados": []}
    prev_run = previous_run(run) if run.kind == "MENSAL" else None
    if prev_run is None:
        return {"anterior": "", "incluidos": [], "excluidos": [], "alterados": []}
    prev = {s["chave"]: s for s in services.slips(prev_run)}
    return {"anterior": "%02d/%d" % services.comp_of(prev_run)[::-1],
            "incluidos": [{"nome": s["nome"], "matricula": s["matricula"], "liquido": str(s["liquido"])} for k, s in cur.items() if k not in prev],
            "excluidos": [{"nome": s["nome"], "matricula": s["matricula"], "liquido": str(s["liquido"])} for k, s in prev.items() if k not in cur],
            "alterados": [{"nome": s["nome"], "matricula": s["matricula"], "anterior": str(prev[k]["liquido"]), "liquido": str(s["liquido"])}
                          for k, s in cur.items() if k in prev and prev[k]["liquido"] != s["liquido"]]}


def _movimentacoes(d, run):
    m = movements(run)
    if run.kind == "SUPLEMENTAR":
        d.heading("Beneficiários contemplados nesta suplementar")
    else:
        d.text(f"Comparação com a folha mensal de {m['anterior']}." if m["anterior"] else "Sem folha mensal anterior para comparar.")
        d.heading(f"Incluídos ({len(m['incluidos'])})")
    d.columns([("Matrícula", 70, "l"), ("Nome", 281, "l"), ("Anterior", 90, "r"), ("Líquido", 90, "r")])
    for r in m["incluidos"]:
        d.row([r["matricula"], r["nome"], "", _money(r["liquido"])])
    if run.kind == "SUPLEMENTAR":
        return
    d.heading(f"Excluídos ({len(m['excluidos'])})")
    for r in m["excluidos"]:
        d.row([r["matricula"], r["nome"], _money(r["liquido"]), ""])
    d.heading(f"Valor alterado ({len(m['alterados'])})")
    for r in m["alterados"]:
        d.row([r["matricula"], r["nome"], _money(r["anterior"]), _money(r["liquido"])])


def _bancaria(d, slips):
    d.columns([("Matrícula", 55, "l"), ("Nome", 206, "l"), ("Banco", 40, "l"), ("Agência", 60, "l"), ("Conta", 90, "l"), ("Líquido", 80, "r")])
    total = ZERO
    missing = 0
    for s in sorted(slips, key=lambda x: (x["banco"].get("banco") or "999", x["nome"])):
        if s["liquido"] <= 0:
            continue
        b = s["banco"]
        if not b:
            missing += 1
        d.row([s["matricula"], s["nome"], b.get("banco", "SEM CONTA"), b.get("agencia", ""),
               f"{b.get('conta', '')}{'-' + b['conta_dv'] if b.get('conta_dv') else ''}", _money(s["liquido"])])
        total += s["liquido"]
    d.row(["", "TOTAL", "", "", "", _money(total)], bold=True)
    if missing:
        d.text(f"Atenção: {missing} beneficiário(s) sem conta bancária vigente.")


def build(pp, kind: str) -> bytes:
    run = pp.run
    if kind not in KINDS:
        from apps.core.exceptions import BusinessRuleError

        raise BusinessRuleError("Demonstrativo inválido.")
    d = _Doc(pp, KINDS[kind])
    rows = services.slips(run) if run else []
    sup = (run.supplement or {}) if run else {}
    if sup:
        d.text(f"Suplementar nº {run.sequence}: {sup.get('tipo_display', '')}. Referência {sup.get('referencia_de', '')} a {sup.get('referencia_ate', '')}. "
               f"Motivo: {sup.get('motivo', '')} Fundamento: {sup.get('fundamento', '')} Documento: {sup.get('documento', '')}")
    if kind == "movimentacoes":
        _movimentacoes(d, run)
    else:
        {"sintetica": _sintetica, "analitica": _analitica, "previdenciario": _previdenciario, "irrf": _irrf,
         "consignacoes": _consignacoes, "bancaria": _bancaria}[kind](d, rows)
    return d.done()


def final_report(pp, user, text: str) -> bytes:
    d = _Doc(pp, "Relatório final do processo de folha")
    run = pp.run
    t = run.totals or {}
    d.heading("Folha")
    d.text(f"{services.run_label(run)} | Proventos R$ {_money(t.get('proventos'))} | Descontos R$ {_money(t.get('descontos'))} | Líquido R$ {_money(t.get('liquido'))}")
    d.heading("Responsáveis e atestos")
    for a in pp.attestations.select_related("created_by"):
        who = a.created_by.get_full_name() or a.created_by.username if a.created_by_id else ""
        when = timezone.localtime(a.created_at)
        d.text(f"{a.get_kind_display()} (versão {a.version_number}) - {who} em {when:%d/%m/%Y %H:%M}" + (f" - INVALIDADO: {a.invalidated_reason}" if a.invalidated_at else ""))
    d.heading("Registros e documentos")
    for r in pp.records.filter(active=True).select_related("attachment"):
        sha = f" | SHA-256 {r.attachment.sha256[:16]}" if r.attachment_id else ""
        amount = f" | R$ {_money(r.amount)}" if r.amount is not None else ""
        d.text(f"{r.get_kind_display()} {r.number}{amount} {f'| {r.date:%d/%m/%Y}' if r.date else ''}{sha}")
    d.heading("Encargos")
    for c in services.charges(pp):
        d.text(f"{c['nome']}: apurado R$ {_money(c['apurado'])}" + (f" | registrado R$ {_money(c['registrado'])}" if c["registrado"] else ""))
    d.heading("Verificação do encerramento")
    for c in services.closing_check(pp):
        d.text(f"[{'OK' if c['ok'] else 'PENDENTE'}] {c['item']} {c['detalhe']}")
    d.heading("Despacho final")
    d.text(text)
    d.text(f"Concluído por {user.get_full_name() or user.username} em {timezone.localtime():%d/%m/%Y %H:%M}.")
    return d.done()
