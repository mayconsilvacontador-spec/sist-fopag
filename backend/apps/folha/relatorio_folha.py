"""
Relatório da folha processada (analítica + resumos), no modelo usado pela PREVIBAM: por beneficiário/servidor as
rubricas (evento, referência, proventos, descontos) com os totais; depois o resumo por rubrica, o resumo por tipo de
benefício (com/sem paridade) ou por órgão, e o demonstrativo de inativos e pensionistas (ou dos ativos).

Separado por GRUPO e PLANO, como exigido:
- Aposentadorias e Pensões: Plano Financeiro, Plano Previdenciário e Plano Previdenciário — Compra de Vidas
  (a massa da folha de benefícios, `PayrollGroup.segment`);
- Ativos: Plano Financeiro, Plano Previdenciário (efetivos, pela massa do vínculo), Comissionados e Estagiários
  (tipo de vínculo 5 e 6 — fora do RPPS).
Lê só folhas já CALCULADAS (o que foi processado); nada é recalculado aqui.
"""
from collections import OrderedDict
from decimal import Decimal

from django.utils import timezone

from apps.core.exceptions import BusinessRuleError

GROUPS = {"APOSENTADORIA": "Aposentadorias", "PENSAO": "Pensões", "ATIVOS": "Ativos"}
BEN_PLANS = {"FINANCEIRO": "Plano Financeiro", "PREVIDENCIARIO": "Plano Previdenciário",
             "COMPRA_VIDAS": "Plano Previdenciário — Compra de Vidas"}
ACT_PLANS = {"FINANCEIRO": "Plano Financeiro", "PREVIDENCIARIO": "Plano Previdenciário", "COMISSIONADOS": "Comissionados",
             "ESTAGIARIOS": "Estagiários"}
ZERO = Decimal("0")


def plans_for(group: str) -> dict:
    return ACT_PLANS if group == "ATIVOS" else BEN_PLANS


def _money(v) -> str:
    return f"{Decimal(v or 0):,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")


def _cargo(b) -> str:
    link = b.concession.link if b.concession_id and b.concession.link_id else None
    if link is None:
        from apps.employment.models import EmploymentLink

        link = (EmploymentLink.objects.filter(person=b.instituidor or b.beneficiary).select_related("position")
                .order_by("-position_start").first())
    return link.position.name if link else ""


def _benefit_label(b) -> str:
    base = b.get_modality_display() if b.kind == "APOSENTADORIA" and b.modality else b.get_kind_display()
    if b.kind == "APOSENTADORIA" and not base.upper().startswith("APOSENTADORIA"):
        base = f"Aposentadoria {base[:1].lower()}{base[1:]}"
    return base.upper() + (" (COM PARIDADE)" if b.paridade else "")


def collect(inst, year: int, month: int, group: str, plan: str = "") -> dict:
    if group not in GROUPS:
        raise BusinessRuleError("Escolha o grupo: Aposentadorias, Pensões ou Ativos.")
    if plan and plan not in plans_for(group):
        raise BusinessRuleError("Plano inválido para este grupo.")
    blocks = []
    if group == "ATIVOS":
        from apps.pessoal.models import ActivePayslip

        qs = (ActivePayslip.objects.filter(run__institution=inst, run__year=year, run__month=month, run__kind="MENSAL")
              .exclude(run__status="ABERTA").select_related("person", "link", "link__organ", "run")
              .prefetch_related("items__rubric").order_by("person__name"))
        if plan in ("FINANCEIRO", "PREVIDENCIARIO"):
            qs = qs.filter(segment=plan, link__link_type__lte=4)
        elif plan == "COMISSIONADOS":
            qs = qs.filter(link__link_type=5)
        elif plan == "ESTAGIARIOS":
            qs = qs.filter(link__link_type=6)
        for s in qs:
            items = list(s.items.all())
            rpps = s.link.link_type <= 4 and s.link.regime == "ESTATUTARIO"
            contrib = sum((i.amount for i in items if i.kind == "DESCONTO" and (
                (i.rubric and i.rubric.calc in ("CONTRIB_RPPS", "CONTRIB_INSS")) or "INSS" in i.name.upper() or "PREVID" in i.name.upper())), ZERO)
            blocks.append({
                "rpps": rpps, "contrib": contrib,
                "instituidor": "", "matricula": s.registration, "nome": s.person.name, "tipo": s.position_name.upper(),
                "cpf": s.person.cpf, "cargo": s.link.organ.name, "inicio": s.link.position_start,
                "chave": s.link.organ.name, "paridade": None, "rpps_base": s.rpps_base, "patronal": s.employer_contribution,
                "itens": [{"codigo": i.code, "descricao": i.name, "ref": i.reference, "kind": i.kind, "valor": i.amount}
                          for i in s.items.all()],
                "proventos": s.gross, "descontos": s.discounts, "liquido": s.net})
    else:
        from .models import PayrollEntry

        qs = (PayrollEntry.objects.filter(run__payroll_group__institution=inst, run__competence__year=year,
                                          run__competence__month=month, run__kind="MENSAL", benefit__kind=group)
              .exclude(run__status="ABERTA")
              .select_related("benefit", "benefit__instituidor", "benefit__concession__link__position", "beneficiary",
                              "run__payroll_group")
              .prefetch_related("items").order_by("benefit__instituidor__name", "beneficiary__name"))
        if plan:
            qs = qs.filter(run__payroll_group__segment=plan)
        for e in qs:
            b = e.benefit
            blocks.append({
                "instituidor": b.instituidor.name if b.instituidor_id else "", "matricula": b.registration,
                "nome": e.beneficiary.name, "tipo": _benefit_label(b), "cpf": e.beneficiary.cpf,
                "cargo": "PENSÃO POR MORTE" if b.kind == "PENSAO" else _cargo(b).upper(), "inicio": b.start_date,
                "chave": _benefit_label(b), "paridade": b.paridade, "rpps_base": e.rpps_base, "patronal": ZERO,
                "rpps": True, "contrib": ZERO,
                "itens": [{"codigo": i.code, "descricao": i.name, "ref": i.reference, "kind": i.kind, "valor": i.amount}
                          for i in e.items.all()],
                "proventos": e.gross, "descontos": e.discounts, "liquido": e.net})
    order = {"PROVENTO": 0, "DESCONTO": 1, "INFORMATIVA": 2}  # como no relatório da folha: proventos, depois descontos
    for bl in blocks:
        bl["itens"].sort(key=lambda i: (order.get(i["kind"], 3), i["codigo"]))
    # resumo por rubrica
    rub: "OrderedDict[tuple, dict]" = OrderedDict()
    for bl in blocks:
        for i in bl["itens"]:
            if i["kind"] == "INFORMATIVA":
                continue
            r = rub.setdefault((i["codigo"], i["descricao"]), {"ocorrencias": 0, "proventos": ZERO, "descontos": ZERO})
            r["ocorrencias"] += 1
            r["proventos" if i["kind"] == "PROVENTO" else "descontos"] += i["valor"]
    # resumo por tipo de benefício (com/sem paridade) ou por órgão (ativos)
    tipos: dict = {}
    for bl in blocks:
        head = ("" if group == "ATIVOS" else "BENEFÍCIOS COM PARIDADE" if bl["paridade"] else "BENEFÍCIOS SEM PARIDADE")
        t = tipos.setdefault(head, {"ocorrencias": 0, "proventos": ZERO, "descontos": ZERO, "itens": {}})
        sub = t["itens"].setdefault(bl["chave"], {"ocorrencias": 0, "proventos": ZERO, "descontos": ZERO})
        for x in (t, sub):
            x["ocorrencias"] += 1
            x["proventos"] += bl["proventos"]
            x["descontos"] += bl["descontos"]
    com_base = [bl for bl in blocks if bl["rpps_base"]]
    demo = {
        "pessoas": len(blocks), "proventos": sum((bl["proventos"] for bl in blocks), ZERO),
        "descontos": sum((bl["descontos"] for bl in blocks), ZERO), "liquido": sum((bl["liquido"] for bl in blocks), ZERO),
        "base_rpps": sum((bl["rpps_base"] for bl in com_base), ZERO), "com_desconto": len(com_base),
        "patronal": sum((bl["patronal"] for bl in blocks), ZERO),
        # ativos: efetivos/estáveis (RPPS) × comissionados/estagiários (RGPS), como no demonstrativo da folha de vencimento
        "efetivos": sum(1 for bl in blocks if bl["rpps"]), "efetivos_valor": sum((bl["proventos"] for bl in blocks if bl["rpps"]), ZERO),
        "rgps": sum(1 for bl in blocks if not bl["rpps"]), "rgps_valor": sum((bl["proventos"] for bl in blocks if not bl["rpps"]), ZERO),
        "contrib_rpps": sum((bl["contrib"] for bl in blocks if bl["rpps"]), ZERO),
        "contrib_rgps": sum((bl["contrib"] for bl in blocks if not bl["rpps"]), ZERO),
    }
    return {"grupo": group, "grupo_nome": GROUPS[group], "plano": plan,
            "plano_nome": plans_for(group).get(plan, "Todos os planos"), "ano": year, "mes": month, "blocos": blocks,
            "rubricas": [{"codigo": k[0], "descricao": k[1], **v} for k, v in rub.items()],
            "tipos": [{"titulo": k, **{x: y for x, y in v.items() if x != "itens"},
                       "itens": [{"titulo": a, **b} for a, b in v["itens"].items()]} for k, v in tipos.items()],
            "demonstrativo": demo}


# ------------------------------------------------------------------ PDF
# Desenhado com as colunas em posições fixas (como o relatório "Folha Analítica (Processada)"): evento à esquerda,
# referência, proventos, descontos e líquido alinhados à direita; cabeçalho com brasão e rodapé com página/endereço.
X_EVT, X_REF, X_PROV, X_DESC, X_LIQ = 30, 360, 450, 520, 566
TOP, BOTTOM = 128, 790


def _safe(s) -> str:
    """A fonte padrão do PDF não tem travessão nem aspas curvas: troca por equivalentes simples."""
    return (str(s).replace("—", "-").replace("–", "-").replace("“", '"').replace("”", '"').replace("’", "'"))


class _Pdf:
    def __init__(self, inst, title: str, filters: str):
        import pymupdf

        self.pm, self.doc = pymupdf, pymupdf.open()
        self.title, self.filters, self.inst = _safe(title), _safe(filters), inst
        self.page, self.y = None, 0
        self.crest = None
        if inst.coat_of_arms:
            try:
                with inst.coat_of_arms.open("rb") as fh:
                    self.crest = fh.read()
            except OSError:  # arquivo do brasão não encontrado: o relatório sai sem ele
                self.crest = None
        self.new_page()

    def new_page(self, header=True):
        self.page = self.doc.new_page(width=595, height=842)
        if self.crest:
            try:
                self.page.insert_image(self.pm.Rect(30, 16, 150, 70), stream=self.crest, keep_proportion=True)
            except Exception:  # imagem que o PyMuPDF não abre: segue sem o brasão
                pass
        self.page.insert_textbox(self.pm.Rect(30, 78, 565, 98), self.title, fontsize=10.5, fontname="hebo", align=1)
        self.page.insert_textbox(self.pm.Rect(30, 97, 565, 122), self.filters, fontsize=7.5, fontname="hebo", align=1)
        self.y = TOP
        if header:
            self.header_row(["EVENTO:", "REF:", "PROVENTOS:", "DESCONTOS:", ""])

    def need(self, h):
        if self.y + h > BOTTOM:
            self.new_page()

    def text(self, x, s, bold=False, size=7.5, right=False):
        font = "hebo" if bold else "helv"
        s = _safe(s)
        if right:
            x -= self.pm.get_text_length(s, fontname=font, fontsize=size)
        self.page.insert_text((x, self.y), s, fontsize=size, fontname=font)

    def header_row(self, cols, bold=True):
        self.page.draw_rect(self.pm.Rect(28, self.y - 9, 567, self.y + 3), color=None, fill=(0.88, 0.88, 0.88))
        self.text(X_EVT, cols[0], bold)
        for x, c in zip((X_REF, X_PROV, X_DESC, X_LIQ), cols[1:]):
            if c:
                self.text(x, c, bold, right=True)
        self.y += 13

    def row(self, evt, ref="", prov="", desc="", liq="", bold=False, size=7.5):
        self.need(11)
        width = (X_REF - 70 - X_EVT) if ref != "" else (X_PROV - 70 - X_EVT)
        evt = str(evt)
        while self.pm.get_text_length(evt, fontname="hebo" if bold else "helv", fontsize=size) > width and len(evt) > 10:
            evt = evt[:-2]
        self.text(X_EVT, evt, bold, size)
        for x, v in zip((X_REF, X_PROV, X_DESC, X_LIQ), (ref, prov, desc, liq)):
            if v != "":
                self.text(x, v, bold, size, right=True)
        self.y += 11

    def line(self, dashed=False, x0=28, x1=567):
        self.page.draw_line((x0, self.y - 6), (x1, self.y - 6), color=(0.45, 0.45, 0.45), width=0.5,
                            dashes="[2 2] 0" if dashed else None)
        self.y += 4

    def title_block(self, s):
        self.need(40)
        self.y += 6
        self.page.insert_textbox(self.pm.Rect(30, self.y - 10, 565, self.y + 6), _safe(s), fontsize=8.5, fontname="hebo", align=1)
        self.y += 14

    def finish(self) -> bytes:
        now = timezone.localtime(timezone.now())
        foot = " - ".join(x for x in (self.inst.name, self.inst.address, self.inst.city) if x)
        n = self.doc.page_count
        for i, pg in enumerate(self.doc, start=1):
            pg.insert_text((30, 812), now.strftime("%d/%m/%Y - %H:%M:%S"), fontsize=7)
            pg.insert_text((480, 812), f"Página: {i} de {n}", fontsize=7)
            pg.insert_textbox(self.pm.Rect(30, 818, 565, 834), _safe(foot), fontsize=6.5, align=1)
        return self.doc.tobytes(garbage=3, deflate=True)


def pdf(inst, data: dict) -> bytes:
    ben = data["grupo"] != "ATIVOS"
    title = (f"Folha Analítica de {'Benefícios' if ben else 'Vencimento'} (Processada) - "
             f"Competência: {data['mes']:02d}/{data['ano']}")
    filtros = f"Grupo: {data['grupo_nome'].upper()} - Plano: {data['plano_nome'].upper()} - Folha: MENSAL-NORMAL"
    w = _Pdf(inst, title, filtros)
    if not data["blocos"]:
        w.row("Nenhum registro nesta competência para o grupo/plano escolhido (a folha precisa estar calculada).")
    for bl in data["blocos"]:
        itens = [i for i in bl["itens"] if i["kind"] != "INFORMATIVA"]
        w.need(36 + 11 * len(itens))
        cpf = bl["cpf"] or ""
        cpf = f"{cpf[:3]}.{cpf[3:6]}.{cpf[6:9]}-{cpf[9:]}" if len(cpf) == 11 else cpf
        ini = f'{bl["inicio"]:%d/%m/%Y}' if bl["inicio"] else ""
        if ben:
            if bl["instituidor"]:
                w.row(f"INSTITUIDOR: {bl['instituidor']}", bold=True)
            w.text(X_EVT, f"BENEFICIÁRIO: {bl['matricula'] or ''} - {bl['nome']}", True, 6.8)
            w.text(X_PROV - 70, bl["tipo"], True, 6.8)
            w.y += 13
            w.text(X_EVT, f"{cpf} - {bl['cargo'] or ''}", True)
            w.text(X_DESC, "INÍCIO:", right=True)
            w.text(X_LIQ, ini, right=True)
            w.y += 13
        else:
            w.row(f"{bl['matricula'] or ''} - {bl['nome']}", bold=True)
            w.text(X_EVT, f"{cpf} - {bl['tipo']}", True)
            w.text(X_REF, "DATA DE INÍCIO:", right=True)
            w.text(X_PROV, ini, right=True)
            w.y += 11
        for i in itens:
            w.row(f"{i['codigo']} - {i['descricao']}", i["ref"] or "0,00",
                  _money(i["valor"]) if i["kind"] == "PROVENTO" else "0,00",
                  _money(i["valor"]) if i["kind"] == "DESCONTO" else "0,00")
        w.line(x0=X_PROV - 60, x1=X_LIQ)
        w.row("", "", _money(bl["proventos"]), _money(bl["descontos"]), _money(bl["liquido"]), bold=True)
        w.line(dashed=True)
        w.y += 4

    d = data["demonstrativo"]
    # resumo por rubrica
    w.new_page(header=False)
    w.title_block(f"RESUMO DA FOLHA — {data['grupo_nome'].upper()} — {data['plano_nome'].upper()} — "
                  f"Competência: {data['mes']:02d}/{data['ano']}")
    w.header_row(["EVENTO:", "Nº OCORRÊNCIAS:", "PROVENTOS:", "DESCONTOS:", ""])
    for r in data["rubricas"]:
        w.row(f"{r['codigo']} - {r['descricao']}", r["ocorrencias"], _money(r["proventos"]), _money(r["descontos"]))
    w.line()
    w.row("Total da Folha:", d["pessoas"], _money(d["proventos"]), _money(d["descontos"]), bold=True)
    # resumo por tipo de benefício (paridade) ou por órgão
    w.title_block("RESUMO POR TIPO DE BENEFÍCIO / PARIDADE" if ben else "RESUMO POR ÓRGÃO")
    w.header_row(["TIPO DE BENEFÍCIO" if ben else "ÓRGÃO", "Nº OCORRÊNCIAS:", "PROVENTOS:", "DESCONTOS:", ""])
    for t in data["tipos"]:
        if t["titulo"]:
            w.row(t["titulo"], t["ocorrencias"], _money(t["proventos"]), _money(t["descontos"]), bold=True)
        for s in t["itens"]:
            w.row(("      - " if t["titulo"] else "") + s["titulo"], s["ocorrencias"], _money(s["proventos"]),
                  _money(s["descontos"]))
        w.line()
    w.row("Total da Folha:", d["pessoas"], _money(d["proventos"]), _money(d["descontos"]), bold=True)
    # demonstrativo
    if ben:
        nome = "INATIVOS" if data["grupo"] == "APOSENTADORIA" else "PENSIONISTAS"
        rows = [(f"REMUNERAÇÃO DOS SERVIDORES {nome}", d["pessoas"], _money(d["proventos"])),
                (f"BASE DE CÁLCULO DA CONTRIBUIÇÃO - RPPS - {nome}", d["com_desconto"], _money(d["base_rpps"])),
                (f"Nº SERVIDORES {nome} COM DESCONTO PREVIDENCIÁRIO", d["com_desconto"], "")]
        title2 = "DEMONSTRATIVO DA FOLHA DE INATIVOS E PENSIONISTAS:"
    else:
        rows = [("REMUNERAÇÃO DOS SERVIDORES EFETIVO/ESTÁVEL", d["efetivos"], _money(d["efetivos_valor"])),
                ("REMUNERAÇÃO DOS SERVIDORES COMISSIONADO/ESTAGIÁRIO", d["rgps"], _money(d["rgps_valor"])),
                ("BASE DE CÁLCULO DA CONTRIBUIÇÃO - RPPS", d["com_desconto"], _money(d["base_rpps"])),
                ("BASE DE CÁLCULO DA CONTRIBUIÇÃO - RGPS", d["rgps"], _money(d["rgps_valor"])),
                ("CONTRIBUIÇÃO SERVIDOR - RPPS", d["efetivos"], _money(d["contrib_rpps"])),
                ("CONTRIBUIÇÃO SERVIDOR - RGPS", d["rgps"], _money(d["contrib_rgps"])),
                ("CONTRIBUIÇÃO PATRONAL - RPPS", d["efetivos"], _money(d["patronal"]))]
        title2 = "DEMONSTRATIVO DA FOLHA DE VENCIMENTO:"
    w.title_block(title2)
    w.header_row(["EVENTO:", "Nº SERVIDORES", "PROVENTOS:", "", ""])
    for a, b, c in rows:
        w.row(a, b, c, bold=True)
    w.line()
    return w.finish()
