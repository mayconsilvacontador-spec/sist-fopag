"""
MIGRAÇÃO DA FOLHA DE ATIVOS de outro sistema informatizado — um Excel com abas, conferido antes de gravar.

Para o SIST calcular a folha igual ao sistema de origem são necessários, além do cadastro do servidor:
- TABELA_VENCIMENTOS: o vencimento de cada cargo/nível COM VIGÊNCIA (os meses antigos usam o valor da época; o
  "vencimento base" do vínculo é só o valor atual, sem histórico);
- RUBRICAS: com o MESMO CÓDIGO do sistema de origem (é por ele que a folha paralela confere rubrica por rubrica),
  a forma de cálculo, a base do percentual, se o valor fixo é proporcional aos dias e se os centavos são
  arredondados ou truncados;
- LANCAMENTOS: o que cada servidor recebe/desconta todo mês (valor fixo ou %), com competência inicial e final.
A ficha financeira do sistema de origem (importada em Folha de Ativos › Ficha financeira) é a PROVA: a folha
paralela (`parallel`) compara cada contracheque calculado pelo SIST com ela, centavo por centavo.
Ordem da importação: rubricas → tabela de vencimentos → servidores → lançamentos (tudo ou nada: `apply=False` desfaz).
"""
import io
import re
from datetime import date
from decimal import Decimal
from types import SimpleNamespace

from django.db import transaction

from apps.audit.services import log_event
from apps.core.exceptions import BusinessRuleError
from apps.people.importers.sprev import RowError

from .models import (
    ActiveEntry, ActiveRubric, FinancialLine, PercentBase, Rounding, RubricCalc, RubricKind, SalaryScale,
)

MODULE = "ativos.migracao"
UNIQUE_CALCS = {RubricCalc.VENCIMENTO, RubricCalc.CONTRIB_RPPS, RubricCalc.CONTRIB_INSS, RubricCalc.IRRF, RubricCalc.FALTAS}

RUBRICAS = [
    ("CODIGO", "Obrigatório. O MESMO código do sistema de origem (ex.: 1, 1426, 32)."),
    ("NOME", "Obrigatório. Ex.: VENCIMENTO, ADI ESPECIAL, FUNDAMP."),
    ("TIPO", "Obrigatório. P = provento (vantagem) ou D = desconto."),
    ("CALCULO", "Obrigatório. VENCIMENTO (tabela de vencimentos), LANCAMENTO (valor fixo ou % lançado por servidor), "
                "ADICIONAL_TEMPO (triênio/quinquênio automático), CONTRIB_RPPS (desconto previdenciário), CONTRIB_INSS "
                "(INSS dos comissionados), IRRF, FALTAS. VENCIMENTO, CONTRIB_RPPS, CONTRIB_INSS, IRRF e FALTAS são únicos: a linha renomeia a rubrica do SIST."),
    ("BASE_PERCENTUAL", "Para lançamento em %: VENCIMENTO (padrão, proporcional aos dias), BASE_RPPS (base da "
                        "contribuição — ex.: plano de saúde) ou PROVENTOS (total de proventos)."),
    ("PROPORCIONAL_DIAS", "S = valor fixo proporcional aos dias trabalhados (admissão/exoneração no mês). N = cheio (padrão)."),
    ("CENTAVOS", "ARREDONDAR (padrão) ou TRUNCAR (muitos sistemas truncam os descontos: 111,7765 vira 111,77)."),
    ("INCIDE_RPPS", "S ou N — entra na base da contribuição previdenciária (padrão S para provento)."),
    ("INCIDE_IRRF", "S ou N — entra na base do imposto de renda (padrão S)."),
    ("PERCENTUAL_PERIODO", "Só ADICIONAL_TEMPO: % a cada período. Ex.: 5."),
    ("A_CADA_ANOS", "Só ADICIONAL_TEMPO: período em anos. Ex.: 3."),
    ("LIMITE_PERCENTUAL", "Só ADICIONAL_TEMPO: limite. Ex.: 35."),
    ("FUNDAMENTACAO", "Lei / artigo."),
]
TABELA = [
    ("CARGO", "Obrigatório. Nome do cargo igual ao cadastro (é criado se não existir)."),
    ("NIVEL", "Classe / nível / referência, igual ao do vínculo. Em branco = vale para todos os níveis do cargo."),
    ("VALOR", "Obrigatório. Vencimento mensal integral. Ex.: 545,00."),
    ("INICIO_VIGENCIA", "Obrigatório. dd/mm/aaaa ou mm/aaaa. Uma linha por reajuste, desde o mês mais antigo da folha."),
    ("LEI", "Lei / decreto do reajuste."),
]
LANCAMENTOS = [
    ("MATRICULA", "Obrigatório. Matrícula do vínculo (igual à aba SERVIDORES ou ao cadastro)."),
    ("CODIGO_RUBRICA", "Obrigatório. Código da aba RUBRICAS, com CALCULO = LANCAMENTO."),
    ("VALOR", "Valor fixo mensal (ex.: 50,00) — OU —"),
    ("PERCENTUAL", "percentual (ex.: 15 ou 9,1) sobre a BASE_PERCENTUAL da rubrica."),
    ("INICIO", "Obrigatório. Competência inicial mm/aaaa."),
    ("FIM", "Competência final mm/aaaa (em branco = sem fim)."),
    ("PARCELAS", "Nº de parcelas (consignações)."),
    ("REFERENCIA", "Contrato / observação."),
]
SHEETS = ("RUBRICAS", "TABELA_VENCIMENTOS", "SERVIDORES", "LANCAMENTOS")


def template_xlsx() -> bytes:
    import openpyxl
    from openpyxl.styles import Alignment, Font, PatternFill

    from apps.people.importers.complementar import SERVIDORES_COLUMNS

    wb = openpyxl.Workbook()
    leia = wb.active
    leia.title = "LEIA-ME"
    for line in [
        ["MODELO DE MIGRAÇÃO DA FOLHA DE ATIVOS — SIST"],
        [],
        ["Para o SIST calcular a folha IGUAL ao sistema de origem, preencha as 4 abas e importe em Folha de Ativos › "
         "Migração de servidores (o sistema confere tudo antes de gravar)."],
        ["1. RUBRICAS — todas as rubricas da folha, com o MESMO CÓDIGO do sistema de origem e a regra de cálculo."],
        ["2. TABELA_VENCIMENTOS — vencimento de cada cargo/nível COM VIGÊNCIA, desde o mês mais antigo que for "
         "calculado. Sem ela, meses antigos usam o vencimento atual do vínculo (erro mais comum)."],
        ["3. SERVIDORES — cadastro e vínculo (mesmas colunas da tabela padrão de servidores)."],
        ["4. LANCAMENTOS — vantagens e descontos fixos de cada servidor (valor ou %), com competência inicial/final."],
        [],
        ["PROVA REAL: importe também a FICHA FINANCEIRA do sistema de origem (Folha de Ativos › Ficha financeira). "
         "Depois de calcular a folha no SIST, a 'Conferência com o sistema anterior' compara cada servidor, rubrica "
         "por rubrica, e aponta qualquer centavo de diferença. Só feche a folha com a conferência zerada."],
        [],
        ["Como descobrir a regra de cada rubrica olhando a ficha financeira antiga:"],
        ["• Valor igual todo mês e cheio no mês de admissão → LANCAMENTO, VALOR fixo, PROPORCIONAL_DIAS = N."],
        ["• Valor que cai pela metade no mês de admissão no dia 16 → proporcional (vencimento, ou % do vencimento)."],
        ["• Valor = x% do vencimento → LANCAMENTO, PERCENTUAL x, BASE_PERCENTUAL VENCIMENTO."],
        ["• Desconto = x% de (vencimento + vantagens que incidem) → BASE_PERCENTUAL BASE_RPPS (ex.: FUNDAMP 9,1%)."],
        ["• Desconto que despreza a 3ª casa (111,7765 → 111,77) → CENTAVOS TRUNCAR."],
        ["• Provento que não entra no desconto previdenciário (ex.: abono) → INCIDE_RPPS N."],
    ]:
        leia.append(line)
    leia["A1"].font = Font(bold=True, size=13)
    leia.column_dimensions["A"].width = 150
    for row in leia.iter_rows(min_row=3):
        row[0].alignment = Alignment(wrap_text=True)

    def sheet(title, cols, required, examples):
        ws = wb.create_sheet(title)
        ws.append([c for c, _ in cols])
        for cell in ws[1]:
            cell.font = Font(bold=True, color="FFFFFF")
            cell.fill = PatternFill("solid", fgColor="9F1239" if cell.value in required else "1E3A5F")
            ws.column_dimensions[cell.column_letter].width = max(14, len(str(cell.value)) + 4)
        for ex in examples:
            ws.append(ex)
        for col in range(1, len(cols) + 1):
            for r in range(2, 501):
                ws.cell(row=r, column=col).number_format = "@"
        ws.freeze_panes = "A2"
        help_ = wb.create_sheet(f"{title[:24]}_AJUDA")
        help_.append(["Coluna", "Como preencher"])
        for c, h in cols:
            help_.append([c, h])
        help_.column_dimensions["A"].width = 22
        help_.column_dimensions["B"].width = 130

    sheet("RUBRICAS", RUBRICAS, {"CODIGO", "NOME", "TIPO", "CALCULO"}, [
        ["1", "VENCIMENTO", "P", "VENCIMENTO", "", "S", "ARREDONDAR", "S", "S"],
        ["1426", "ADI ESPECIAL", "P", "LANCAMENTO", "VENCIMENTO", "", "ARREDONDAR", "S", "S"],
        ["400", "ABONO ESPECIAL", "P", "LANCAMENTO", "", "N", "ARREDONDAR", "N", "S"],
        ["3", "DESCONTO PREVIDENCIA", "D", "CONTRIB_RPPS", "", "", "TRUNCAR", "N", "N"],
        ["32", "FUNDAMP", "D", "LANCAMENTO", "BASE_RPPS", "", "TRUNCAR", "N", "N"],
    ])
    sheet("TABELA_VENCIMENTOS", TABELA, {"CARGO", "VALOR", "INICIO_VIGENCIA"}, [
        ["AGENTE ADMINISTRATIVO", "", "545,00", "01/08/2011", "Lei municipal (exemplo)"],
    ])
    sheet("SERVIDORES", SERVIDORES_COLUMNS, {"CPF", "NOME", "DATA_NASCIMENTO", "SEXO", "ORGAO", "CARGO", "MATRICULA"}, [])
    sheet("LANCAMENTOS", LANCAMENTOS, {"MATRICULA", "CODIGO_RUBRICA", "INICIO"}, [
        ["12345", "1426", "", "15", "08/2011", "", "", ""],
        ["12345", "400", "50,00", "", "08/2011", "", "", ""],
        ["12345", "32", "", "9,1", "08/2011", "", "", ""],
    ])
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


# ================================================================== importação
def _yes(v, default: bool) -> bool:
    s = str(v or "").strip().upper()
    return default if not s else s[:1] in ("S", "Y", "1", "T")


def _comp(v) -> date:
    from .ficha import _comp as comp

    return comp(v)


def _sheets(content: bytes) -> dict[str, list[dict]]:
    import openpyxl

    wb = openpyxl.load_workbook(io.BytesIO(content), read_only=True, data_only=True)
    out = {}
    for ws in wb.worksheets:
        name = ws.title.strip().upper()
        if name not in SHEETS:
            continue
        rows = list(ws.iter_rows(values_only=True))
        if not rows:
            continue
        head = [str(h or "").strip().upper() for h in rows[0]]
        out[name] = [dict(zip(head, r)) for r in rows[1:] if any(v not in (None, "") for v in r)]
    return out


class _Report:
    def __init__(self):
        self.abas, self.erros, self.avisos = {}, [], []

    def ok(self, aba, chave="gravadas"):
        self.abas.setdefault(aba, {"linhas": 0, "gravadas": 0, "atualizadas": 0, "erros": 0})
        self.abas[aba]["linhas"] += 1
        self.abas[aba][chave] += 1

    def err(self, aba, linha, msg):
        self.abas.setdefault(aba, {"linhas": 0, "gravadas": 0, "atualizadas": 0, "erros": 0})
        self.abas[aba]["linhas"] += 1
        self.abas[aba]["erros"] += 1
        if len(self.erros) < 300:
            self.erros.append({"aba": aba, "linha": linha, "mensagem": msg})


def _rubrics(inst, rows, rep):
    from apps.people.importers.sprev import _dec, _s

    from .services import ensure_default_rubrics, validate_rubric

    ensure_default_rubrics(inst)
    for i, row in enumerate(rows, start=2):
        try:
            code, name = _s(row.get("CODIGO"))[:10], _s(row.get("NOME")).upper()[:120]
            code = code[:-2] if code.endswith(".0") else code
            kind = {"P": RubricKind.PROVENTO, "D": RubricKind.DESCONTO}.get(_s(row.get("TIPO")).upper()[:1])
            calc = _s(row.get("CALCULO")).upper() or RubricCalc.LANCAMENTO
            if not code or not name or kind is None:
                raise BusinessRuleError("CODIGO, NOME e TIPO (P ou D) são obrigatórios")
            if calc not in RubricCalc.values:
                raise BusinessRuleError(f"CALCULO inválido: {calc}")
            base = _s(row.get("BASE_PERCENTUAL")).upper() or PercentBase.VENCIMENTO
            rounding = _s(row.get("CENTAVOS")).upper() or Rounding.ARREDONDAR
            if base not in PercentBase.values or rounding not in Rounding.values:
                raise BusinessRuleError("BASE_PERCENTUAL ou CENTAVOS inválido")
            same_code = ActiveRubric.objects.filter(institution=inst, code=code).first()
            if calc in UNIQUE_CALCS:  # renomeia a rubrica única do SIST (vencimento, contribuição, IRRF, faltas)
                r = ActiveRubric.objects.filter(institution=inst, calc=calc, active=True).first() or ActiveRubric(
                    institution=inst, calc=calc)
                if same_code and same_code.pk != r.pk:
                    raise BusinessRuleError(f"o código {code} já é da rubrica {same_code.name}")
            else:
                r = same_code or ActiveRubric(institution=inst)
                if not r._state.adding and r.calc in UNIQUE_CALCS:
                    raise BusinessRuleError(f"o código {code} é da rubrica calculada {r.name}")
            new = r._state.adding
            r.code, r.name, r.kind, r.calc = code, name, kind, calc
            r.percent_base, r.rounding = base, rounding
            r.prorate = _yes(row.get("PROPORCIONAL_DIAS"), False)
            taxes = (RubricCalc.CONTRIB_RPPS, RubricCalc.CONTRIB_INSS, RubricCalc.IRRF)
            r.inc_rpps = _yes(row.get("INCIDE_RPPS"), kind == RubricKind.PROVENTO) if calc not in taxes else False
            r.inc_ir = _yes(row.get("INCIDE_IRRF"), True) if calc not in taxes else False
            if calc == RubricCalc.ADICIONAL_TEMPO:
                r.percent, r.max_percent = _dec(row.get("PERCENTUAL_PERIODO")), _dec(row.get("LIMITE_PERCENTUAL"))
                r.period_years = int(_dec(row.get("A_CADA_ANOS")) or 0) or None
            r.legal_basis = _s(row.get("FUNDAMENTACAO"))[:200]
            r.active = True
            validate_rubric(r)
            r.save()
            rep.ok("RUBRICAS", "gravadas" if new else "atualizadas")
        except (BusinessRuleError, ValueError, RowError) as e:
            rep.err("RUBRICAS", i, str(e))


def _scales(inst, rows, rep):
    from apps.cadastros.models import Position
    from apps.people.importers.sprev import _date, _dec, _s

    from .services import new_scale

    parsed = []
    for i, row in enumerate(rows, start=2):
        try:
            name = _s(row.get("CARGO")).upper()
            value = _dec(row.get("VALOR"))
            raw = _s(row.get("INICIO_VIGENCIA"))
            start = (_comp(raw) if re.fullmatch(r"\d{1,2}[/\-.]\d{4}", raw) else _date(raw)) if raw else None
            if not name or value is None or start is None:
                raise BusinessRuleError("CARGO, VALOR e INICIO_VIGENCIA são obrigatórios")
            parsed.append((i, name, _s(row.get("NIVEL")).upper(), value, start, _s(row.get("LEI"))))
        except (BusinessRuleError, ValueError, RowError) as e:
            rep.err("TABELA_VENCIMENTOS", i, str(e))
    for i, name, level, value, start, law in sorted(parsed, key=lambda p: (p[1], p[2], p[4])):
        try:
            pos = (Position.objects.filter(institution=inst, name__iexact=name).first()
                   or Position.objects.create(institution=inst, name=name))
            same = SalaryScale.objects.filter(institution=inst, position=pos, level=level, valid_from=start).first()
            if same:
                if same.amount != value:
                    raise BusinessRuleError(f"já existe vigência {start:%d/%m/%Y} com valor {same.amount} (histórico não é sobrescrito)")
                rep.ok("TABELA_VENCIMENTOS", "atualizadas")
                continue
            new_scale(inst, position=pos, level=level, amount=value, valid_from=start, legal_basis=law)
            rep.ok("TABELA_VENCIMENTOS")
        except BusinessRuleError as e:
            rep.err("TABELA_VENCIMENTOS", i, str(e))


def _servants(inst, rows, rep):
    from apps.people.importers.sprev import SprevImporter

    res = SprevImporter(inst, SimpleNamespace(pk="migração da folha"), "Migração da folha de ativos").run(
        [("SERVIDORES", rows)], apply=True)  # dentro da transação da migração (desfeita na conferência)
    arq = (res.get("arquivos") or [{}])[0]
    if arq.get("tipo") == "Não reconhecido":
        rep.err("SERVIDORES", "-", "Cabeçalho não reconhecido: use as colunas da aba SERVIDORES do modelo.")
        return
    rep.abas["SERVIDORES"] = {"linhas": arq.get("linhas", 0), "gravadas": arq.get("validas", 0), "atualizadas": 0,
                              "erros": arq.get("erros", 0)}
    for e in res.get("erros", [])[:200]:
        rep.erros.append({"aba": "SERVIDORES", "linha": e.get("linha"), "mensagem": e.get("mensagem")})
    for a in res.get("avisos", [])[:100]:
        rep.avisos.append({"aba": "SERVIDORES", "linha": a.get("linha"), "mensagem": a.get("mensagem")})


def _entries(inst, rows, rep):
    from apps.employment.models import EmploymentLink
    from apps.people.importers.sprev import _dec, _s

    from .services import validate_entry

    for i, row in enumerate(rows, start=2):
        try:
            reg = _s(row.get("MATRICULA"))
            reg = reg[:-2] if reg.endswith(".0") else reg
            links = list(EmploymentLink.objects.filter(institution=inst, registration=reg))
            if not links:
                raise BusinessRuleError(f"matrícula {reg} não encontrada (importe a aba SERVIDORES ou confira o cadastro)")
            if len(links) > 1:
                raise BusinessRuleError(f"matrícula {reg} existe em mais de um órgão")
            code = _s(row.get("CODIGO_RUBRICA"))
            code = code[:-2] if code.endswith(".0") else code
            rubric = ActiveRubric.objects.filter(institution=inst, code=code).first()
            if rubric is None:
                raise BusinessRuleError(f"rubrica {code} não cadastrada (aba RUBRICAS)")
            start = _comp(row.get("INICIO"))
            end = _comp(row.get("FIM")) if _s(row.get("FIM")) else None
            amount, pct = _dec(row.get("VALOR")), _dec(row.get("PERCENTUAL"))
            e = (ActiveEntry.objects.filter(link=links[0], rubric=rubric, start=start).first()
                 or ActiveEntry(institution=inst, link=links[0], rubric=rubric, start=start))
            new = e._state.adding
            e.amount, e.percent, e.end = amount, pct, end
            e.installments = int(_dec(row.get("PARCELAS")) or 0) or None
            e.reference, e.active = _s(row.get("REFERENCIA"))[:60], True
            validate_entry(e)
            e.save()
            rep.ok("LANCAMENTOS", "gravadas" if new else "atualizadas")
        except (BusinessRuleError, ValueError, RowError) as e:
            rep.err("LANCAMENTOS", i, str(e))


def import_workbook(institution, content: bytes, file_name: str, *, apply: bool) -> dict:
    if not file_name.lower().endswith((".xlsx", ".xlsm")):
        raise BusinessRuleError("Envie o modelo de migração em Excel (.xlsx).")
    try:
        sheets = _sheets(content)
    except Exception as exc:  # noqa: BLE001
        raise BusinessRuleError("Não foi possível abrir o Excel.") from exc
    if not sheets:
        raise BusinessRuleError(f"Nenhuma aba reconhecida ({', '.join(SHEETS)}). Baixe o modelo de migração.")
    rep = _Report()
    with transaction.atomic():
        if "RUBRICAS" in sheets:
            _rubrics(institution, sheets["RUBRICAS"], rep)
        if "TABELA_VENCIMENTOS" in sheets:
            _scales(institution, sheets["TABELA_VENCIMENTOS"], rep)
        if "SERVIDORES" in sheets:
            _servants(institution, sheets["SERVIDORES"], rep)
        if "LANCAMENTOS" in sheets:
            _entries(institution, sheets["LANCAMENTOS"], rep)
        total_err = sum(a["erros"] for a in rep.abas.values())
        result = {"abas": rep.abas, "erros": rep.erros, "avisos": rep.avisos, "total_erros": total_err,
                  "gravado": bool(apply and not total_err)}
        if not apply or total_err:
            transaction.set_rollback(True)  # conferência, ou erro em alguma linha: nada é gravado
        else:
            log_event("CREATE", module=MODULE, object_repr=f"Migração da folha de ativos: {file_name}",
                      extra={k: v["gravadas"] + v["atualizadas"] for k, v in rep.abas.items()})
    if apply and total_err:
        result["mensagem"] = "Há linhas com erro: nada foi gravado. Corrija e envie de novo."
    return result


# ================================================================== folha paralela (prova real)
def parallel(run) -> dict:
    """
    Compara cada contracheque da folha do SIST com a ficha financeira importada do sistema de origem na mesma
    competência, rubrica por rubrica (pelo CÓDIGO), e os totais. Diferença de 1 centavo já aparece.
    """
    comp = date(run.year, run.month, 1)
    servers, ok, diverge, without = [], 0, 0, 0
    for slip in run.payslips.select_related("person", "link").prefetch_related("items"):
        lines = list(FinancialLine.objects.filter(person=slip.person, competence=comp,
                                                  payroll_kind="MENSAL" if run.kind == "MENSAL" else "DECIMO"))
        if slip.link_id and any(ln.link_id == slip.link_id for ln in lines):
            lines = [ln for ln in lines if ln.link_id == slip.link_id]
        if not lines:
            without += 1
            servers.append({"matricula": slip.registration, "nome": slip.person.name, "situacao": "SEM_FICHA",
                            "diferencas": [], "sist": {"proventos": str(slip.gross), "descontos": str(slip.discounts),
                                                       "liquido": str(slip.net)}, "anterior": None})
            continue
        sist = {}
        for it in slip.items.all():
            sist.setdefault(it.code, [it.name, Decimal("0")])[1] += it.amount
        old = {}
        for ln in lines:
            if ln.nature in ("PROVENTO", "DESCONTO"):
                old.setdefault(ln.code, [ln.name, Decimal("0"), ln.nature])[1] += ln.amount
        diffs = []
        for code in sorted(set(sist) | set(old), key=lambda c: (len(c), c)):
            a, b = sist.get(code, [None, Decimal("0")])[1], old.get(code, [None, Decimal("0")])[1]
            if a != b:
                diffs.append({"codigo": code, "rubrica": (sist.get(code) or old.get(code))[0], "sist": str(a),
                              "anterior": str(b), "diferenca": str(a - b)})
        prev = {"proventos": sum((v[1] for v in old.values() if v[2] == "PROVENTO"), Decimal("0")),
                "descontos": sum((v[1] for v in old.values() if v[2] == "DESCONTO"), Decimal("0"))}
        prev["liquido"] = prev["proventos"] - prev["descontos"]
        status = "OK" if not diffs else "DIVERGE"
        ok += status == "OK"
        diverge += status == "DIVERGE"
        servers.append({"matricula": slip.registration, "nome": slip.person.name, "situacao": status,
                        "diferencas": diffs,
                        "sist": {"proventos": str(slip.gross), "descontos": str(slip.discounts), "liquido": str(slip.net)},
                        "anterior": {k: str(v) for k, v in prev.items()}})
    servers.sort(key=lambda s: ({"DIVERGE": 0, "SEM_FICHA": 1, "OK": 2}[s["situacao"]], s["nome"]))
    return {"competencia": f"{run.month:02d}/{run.year}", "conferidos": ok + diverge, "iguais": ok,
            "com_diferenca": diverge, "sem_ficha": without, "servidores": servers}
