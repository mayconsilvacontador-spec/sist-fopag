"""
VARIÁVEIS DO MÊS da Folha de Ativos — uma planilha com tudo o que muda na competência (horas extras, gratificações
eventuais, descontos avulsos, faltas...), conferida antes de gravar (tela Folha de Pagamento › Lançamentos dos ativos).

Cada linha vira:
- rubrica de LANÇAMENTO → `ActiveEntry` do vínculo a partir da competência escolhida na tela (em branco o FIM = só
  este mês; PARCELAS para descontos parcelados);
- rubrica de FALTAS → evento FALTAS no histórico funcional (dias), que o cálculo desconta;
- rubrica de 1/3 DE FÉRIAS → evento FÉRIAS (DATA_INICIO + DIAS) no histórico funcional: o cálculo paga o 1/3.
Linha igual a um lançamento já gravado (mesmo vínculo, rubrica, competência e valor) é ignorada com aviso: enviar a
mesma planilha duas vezes não duplica nada. Folha do órgão já FECHADA na competência recusa a linha.
Tudo ou nada: com erro em qualquer linha, nada é gravado.
"""
import io
from datetime import date, timedelta

from django.db import transaction

from apps.audit.services import log_event
from apps.core.exceptions import BusinessRuleError
from apps.people.importers.sprev import RowError

from .models import ActiveEntry, ActiveRubric, ActiveRun, RubricCalc, RunStatus

MODULE = "ativos.lancamentos"
COLUMNS = [
    ("MATRICULA", "Obrigatório. Matrícula do servidor."),
    ("ORGAO", "Só se a mesma matrícula existir em mais de um órgão: nome do órgão (igual ao cadastro)."),
    ("CODIGO_RUBRICA", "Obrigatório. Código da rubrica (aba RUBRICAS): de LANÇAMENTO ou de FALTAS."),
    ("VALOR", "Valor do mês (ex.: 350,00) — OU —"),
    ("PERCENTUAL", "percentual (ex.: 50) sobre a base da rubrica (vencimento, base do RPPS ou proventos)."),
    ("DIAS", "Rubrica de FALTAS: dias não abonados no mês. Rubrica de 1/3 DE FÉRIAS: dias de férias (até 30)."),
    ("DATA_INICIO", "Só férias: 1º dia do gozo (dd/mm/aaaa). Em branco = 1º dia da competência."),
    ("ATE", "Competência final mm/aaaa. Em branco = só a competência escolhida na tela."),
    ("PARCELAS", "Nº de parcelas (desconto parcelado). Em branco = não parcelado."),
    ("PROCESSO", "Número do processo / requerimento / ato que autoriza (recomendado)."),
    ("OBSERVACAO", "Texto livre."),
]


def _clean(v) -> str:
    from apps.people.importers.sprev import _s

    s = _s(v)
    return s[:-2] if s.endswith(".0") else s


def template_xlsx(institution, organ=None) -> bytes:
    """Modelo com as abas de consulta: SERVIDORES (ativos do órgão) e RUBRICAS (as que aceitam lançamento)."""
    import openpyxl
    from openpyxl.styles import Alignment, Font, PatternFill

    from apps.employment.models import EmploymentLink

    from .services import ensure_default_rubrics, social_security

    ensure_default_rubrics(institution)
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "VARIAVEIS"
    ws.append([c for c, _ in COLUMNS])
    for cell in ws[1]:
        cell.font = Font(bold=True, color="FFFFFF")
        cell.fill = PatternFill("solid", fgColor="9F1239" if cell.value in ("MATRICULA", "CODIGO_RUBRICA") else "1E3A5F")
        ws.column_dimensions[cell.column_letter].width = max(14, len(str(cell.value)) + 4)
    for col in range(1, len(COLUMNS) + 1):
        for r in range(2, 1001):
            ws.cell(row=r, column=col).number_format = "@"
    ws.freeze_panes = "A2"

    ajuda = wb.create_sheet("AJUDA")
    ajuda.append(["Coluna", "Como preencher"])
    for c, h in COLUMNS:
        ajuda.append([c, h])
    for line in ["", "Uma linha por servidor e por rubrica. A competência é escolhida na tela ao importar.",
                 "Exemplos: horas extras do mês (VALOR, ATE em branco); gratificação de 3 meses (ATE = último mês);",
                 "desconto parcelado em 10x (VALOR da parcela, PARCELAS 10); 2 faltas (rubrica de FALTAS, DIAS 2).",
                 "O sistema confere tudo antes de gravar. Enviar a mesma planilha de novo não duplica os lançamentos."]:
        ajuda.append([line])
    ajuda.column_dimensions["A"].width = 22
    ajuda.column_dimensions["B"].width = 110
    for row in ajuda.iter_rows():
        row[-1].alignment = Alignment(wrap_text=True)

    rub = wb.create_sheet("RUBRICAS")
    rub.append(["CODIGO", "NOME", "TIPO", "USO"])
    for r in ActiveRubric.objects.filter(institution=institution, active=True,
                                         calc__in=[RubricCalc.LANCAMENTO, RubricCalc.FALTAS, RubricCalc.TERCO_FERIAS]
                                         ).order_by("code"):
        rub.append([r.code, r.name, r.get_kind_display(),
                    "DIAS (faltas)" if r.calc == RubricCalc.FALTAS else "DATA_INICIO + DIAS (férias)"
                    if r.calc == RubricCalc.TERCO_FERIAS else f"VALOR ou PERCENTUAL ({r.get_percent_base_display()})"])
    serv = wb.create_sheet("SERVIDORES")
    serv.append(["MATRICULA", "NOME", "ORGAO", "CARGO", "PREVIDENCIA"])
    links = EmploymentLink.objects.filter(institution=institution, status="ATIVO").select_related("person", "organ", "position")
    if organ is not None:
        links = links.filter(organ=organ)
    for lk in links.order_by("organ__name", "person__name"):
        serv.append([lk.registration, lk.person.name, lk.organ.name, lk.position.name, social_security(lk)])
    for sh in (rub, serv):
        for cell in sh[1]:
            cell.font = Font(bold=True)
        for col in "ABCDE":
            sh.column_dimensions[col].width = 18 if col == "A" else 42
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def _rows(content: bytes) -> list[dict]:
    import openpyxl

    wb = openpyxl.load_workbook(io.BytesIO(content), read_only=True, data_only=True)
    ws = next((w for w in wb.worksheets if w.title.strip().upper() == "VARIAVEIS"), wb.worksheets[0])
    rows = list(ws.iter_rows(values_only=True))
    if not rows:
        return []
    head = [str(h or "").strip().upper() for h in rows[0]]
    if "MATRICULA" not in head or "CODIGO_RUBRICA" not in head:
        raise BusinessRuleError("A planilha precisa das colunas MATRICULA e CODIGO_RUBRICA. Baixe o modelo.")
    return [dict(zip(head, r)) for r in rows[1:] if any(v not in (None, "") for v in r)]


def _protocol(inst, text: str):
    """PROCESSO no formato do Protocolo (N/AAAA) e existente → lançamento ligado ao processo; outro texto fica só como
    referência."""
    from apps.protocolo.services import process_for

    if not text or "/" not in text:
        return None
    try:
        return process_for(inst, text)
    except BusinessRuleError:
        return None


def _link(inst, reg: str, organ_name: str):
    from apps.employment.models import EmploymentLink

    links = EmploymentLink.objects.filter(institution=inst, registration=reg).select_related("person", "organ")
    if organ_name:
        links = links.filter(organ__name__iexact=organ_name)
    links = list(links)
    if not links:
        raise BusinessRuleError(f"matrícula {reg} não encontrada{' no órgão ' + organ_name if organ_name else ''}")
    if len(links) > 1:
        ativos = [lk for lk in links if lk.status == "ATIVO"]
        if len(ativos) != 1:
            raise BusinessRuleError(f"matrícula {reg} existe em mais de um órgão: preencha a coluna ORGAO")
        links = ativos
    return links[0]


def import_variables(institution, content: bytes, file_name: str, *, year: int, month: int, apply: bool) -> dict:
    from apps.employment.models import EventType, FunctionalEvent
    from apps.people.importers.sprev import _dec

    from .migracao import _comp
    from .services import validate_entry

    if not file_name.lower().endswith((".xlsx", ".xlsm")):
        raise BusinessRuleError("Envie a planilha de variáveis em Excel (.xlsx).")
    if not (1 <= int(month) <= 12 and 2000 <= int(year) <= 2100):
        raise BusinessRuleError("Competência inválida.")
    comp = date(int(year), int(month), 1)
    try:
        rows = _rows(content)
    except BusinessRuleError:
        raise
    except Exception as exc:  # noqa: BLE001
        raise BusinessRuleError("Não foi possível abrir o Excel.") from exc
    if not rows:
        raise BusinessRuleError("A planilha está vazia.")
    closed = set(ActiveRun.objects.filter(institution=institution, year=comp.year, month=comp.month,
                                          status__in=[RunStatus.FECHADA, RunStatus.PAGA]).values_list("organ_id", flat=True))
    out = {"linhas": len(rows), "lancamentos": 0, "faltas": 0, "ferias": 0, "ignoradas": 0, "erros": [], "avisos": [],
           "itens": [], "competencia": f"{comp:%m/%Y}"}
    with transaction.atomic():
        for i, row in enumerate(rows, start=2):
            try:
                reg, code = _clean(row.get("MATRICULA")), _clean(row.get("CODIGO_RUBRICA"))
                if not reg or not code:
                    raise BusinessRuleError("MATRICULA e CODIGO_RUBRICA são obrigatórios")
                link = _link(institution, reg, _clean(row.get("ORGAO")))
                if link.organ_id in closed:
                    raise BusinessRuleError(f"a folha {comp:%m/%Y} de {link.organ.name} já está fechada")
                rubric = ActiveRubric.objects.filter(institution=institution, code=code, active=True).first()
                if rubric is None:
                    raise BusinessRuleError(f"rubrica {code} não cadastrada ou inativa")
                processo, obs = _clean(row.get("PROCESSO"))[:60], _clean(row.get("OBSERVACAO"))
                proc = _protocol(institution, processo)
                item = {"linha": i, "matricula": reg, "nome": link.person.name, "rubrica": f"{rubric.code} — {rubric.name}"}
                if rubric.calc == RubricCalc.FALTAS:
                    days = int(_dec(row.get("DIAS")) or 0)
                    if not 0 < days <= 30:
                        raise BusinessRuleError("informe os DIAS de falta (1 a 30)")
                    item["valor"] = f"{days} dia(s)"
                    if FunctionalEvent.objects.filter(link=link, event_type=EventType.FALTAS, start_date=comp,
                                                      days=days).exists():
                        out["ignoradas"] += 1
                        out["avisos"].append({"linha": i, "mensagem": f"{reg}: faltas de {comp:%m/%Y} já lançadas — ignorada"})
                        continue
                    FunctionalEvent.objects.create(
                        institution=institution, link=link, event_type=EventType.FALTAS, start_date=comp, days=days,
                        with_pay=False, act_number=processo[:30],
                        description=f"Faltas de {comp:%m/%Y} (planilha de variáveis){' — ' + obs if obs else ''}")
                    out["faltas"] += 1
                elif rubric.calc == RubricCalc.TERCO_FERIAS:
                    from apps.people.importers.sprev import _date

                    days = int(_dec(row.get("DIAS")) or 30)
                    if not 0 < days <= 30:
                        raise BusinessRuleError("DIAS de férias inválido (1 a 30)")
                    start = _date(row.get("DATA_INICIO")) if _clean(row.get("DATA_INICIO")) else comp
                    if start is None:
                        raise BusinessRuleError("DATA_INICIO inválida")
                    item["valor"] = f"férias {start:%d/%m/%Y}, {days} dia(s)"
                    if FunctionalEvent.objects.filter(link=link, event_type=EventType.FERIAS, start_date=start).exists():
                        out["ignoradas"] += 1
                        out["avisos"].append({"linha": i, "mensagem": f"{reg}: férias de {start:%d/%m/%Y} já lançadas — ignorada"})
                        continue
                    FunctionalEvent.objects.create(
                        institution=institution, link=link, event_type=EventType.FERIAS, start_date=start,
                        end_date=start + timedelta(days=days - 1), days=days, act_number=processo[:30],
                        description=f"Férias (planilha de variáveis {comp:%m/%Y}){' — ' + obs if obs else ''}")
                    out["ferias"] += 1
                elif rubric.calc == RubricCalc.LANCAMENTO:
                    amount, pct = _dec(row.get("VALOR")), _dec(row.get("PERCENTUAL"))
                    end = _comp(row.get("ATE")) if _clean(row.get("ATE")) else comp
                    parcelas = int(_dec(row.get("PARCELAS")) or 0) or None
                    if parcelas:
                        end = None  # o parcelado termina sozinho ao pagar a última parcela
                    if ActiveEntry.objects.filter(link=link, rubric=rubric, start=comp, amount=amount, percent=pct,
                                                  active=True).exists():
                        out["ignoradas"] += 1
                        out["avisos"].append({"linha": i, "mensagem": f"{reg}: rubrica {code} de {comp:%m/%Y} já lançada — ignorada"})
                        continue
                    e = ActiveEntry(institution=institution, link=link, rubric=rubric, amount=amount, percent=pct,
                                    start=comp, end=end, installments=parcelas, reference=processo, process=proc,
                                    notes=f"Planilha de variáveis {comp:%m/%Y} ({file_name}).{' ' + obs if obs else ''}")
                    validate_entry(e)
                    e.save()
                    item["valor"] = f"{amount}" if amount is not None else f"{pct:g}%"
                    item["ate"] = "parcelado" if parcelas else f"{end:%m/%Y}"
                    out["lancamentos"] += 1
                else:
                    raise BusinessRuleError(f"a rubrica {code} é calculada pelo sistema e não aceita lançamento")
                if link.status != "ATIVO":
                    out["avisos"].append({"linha": i, "mensagem": f"{reg}: vínculo {link.get_status_display().lower()}"})
                if not processo:
                    out["avisos"].append({"linha": i, "mensagem": f"{reg}: sem número de PROCESSO (recomendado)"})
                if len(out["itens"]) < 500:
                    out["itens"].append(item)
            except (BusinessRuleError, ValueError, RowError) as exc:
                msg = getattr(exc, "detail", exc)
                out["erros"].append({"linha": i, "mensagem": str(msg)})
        out["gravado"] = bool(apply and not out["erros"])
        if not out["gravado"]:
            transaction.set_rollback(True)  # conferência, ou erro em alguma linha: nada é gravado
        else:
            log_event("CREATE", module=MODULE, object_repr=f"Variáveis do mês {comp:%m/%Y}: {file_name}",
                      extra={"lancamentos": out["lancamentos"], "faltas": out["faltas"], "ferias": out["ferias"],
                             "ignoradas": out["ignoradas"]})
    if apply and out["erros"]:
        out["mensagem"] = "Há linhas com erro: nada foi gravado. Corrija e envie de novo."
    return out
