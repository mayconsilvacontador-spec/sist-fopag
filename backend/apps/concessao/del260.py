"""
ARQUIVOS DE IMPORTAÇÃO DA DELIBERAÇÃO TCE-RJ 260/2013 (SIGFIS) — leiaute "Arquivos de Importação — versão 2014
(para servidores civis)" do TCE-RJ. Atos de APOSENTADORIA.

Ordem de importação: AtoApos.txt, TempServAntes.txt, TempServApos.txt, Afastam.txt, FictoFer.txt, FictoLic.txt,
UltRemun.txt, SalContr.txt, Provento.txt, DemMagis.txt, Acumula.txt (cada um só quando há dados).

Convenções do leiaute: N = alinhado à direita com brancos (vazio = brancos); AN = à esquerda com brancos;
V = valor com 2 casas sem separador, zeros à esquerda (vazio = zeros); D = ddmmaaaa. Chave (PK) de todas as
tabelas: Unidade gestora (1-4) + Órgão (5-8) + Matrícula (9-18) + Tipo do ato (19) + Processo (20-39).
Codificação Latin-1 (ISO-8859-1), linhas com CR+LF. Cada linha é conferida pelo tamanho antes de sair.

Pontos do documento oficial a confirmar com o TCE-RJ (repetidos no LEIA-ME do ZIP):
- AtoApos: Modalidade (493-494) e Regra (493) ocupam a mesma posição; grava-se a Modalidade e a Regra é
  informada na tela do SIGFIS.
- 'Tipo do ato' ocupa só a posição 19 em todas as tabelas (o documento cita 2 bytes em algumas).
- A classificação 5 da data de validade cita 70 anos (hoje 75 — EC 88/2015).
"""
import io
import re
import zipfile
from datetime import date, timedelta
from decimal import Decimal, InvalidOperation

from apps.core.exceptions import BusinessRuleError
from apps.core.validators import only_digits

from .models import Modality

ENCODING = "latin-1"
EC20, EC41 = date(1998, 12, 16), date(2003, 12, 31)
ORDER = ["AtoApos.txt", "TempServAntes.txt", "TempServApos.txt", "Afastam.txt", "FictoFer.txt", "FictoLic.txt",
         "UltRemun.txt", "SalContr.txt", "Provento.txt", "DemMagis.txt", "Acumula.txt"]
MODALITIES = {"01": "Voluntária integral", "02": "Voluntária especial", "03": "Voluntária proporcional por idade",
              "04": "Compulsória integral", "05": "Compulsória proporcional", "06": "Invalidez integral",
              "07": "Invalidez proporcional", "08": "Vol. proporcional por tempo de contribuição",
              "09": "Voluntária com redutor"}
TO_CONFIRM = [
    "AtoApos: Modalidade (493-494) e Regra (493) ocupam a mesma posição; o arquivo grava a Modalidade e não grava "
    "a Regra (os campos seguintes começam em 495). Informe a Regra na tela do SIGFIS.",
    "'Tipo do ato' ocupa só a posição 19 em todas as tabelas (o documento cita 2 bytes em algumas).",
    "A classificação 5 da data de validade cita 70 anos (hoje 75 — EC 88/2015).",
]


# ------------------------------------------------------------------ formatos do leiaute
def _latin(s: str) -> str:
    return (s or "").replace("\r", " ").replace("\n", " ").encode(ENCODING, "replace").decode(ENCODING)


def AN(v, n: int) -> str:
    return _latin(str(v or ""))[:n].ljust(n)


def N(v, n: int) -> str:
    s = only_digits(str(v if v is not None else ""))
    return s[-n:].rjust(n) if s else " " * n


def V(v, n: int = 16) -> str:
    cents = int((Decimal(str(v or 0)) * 100).quantize(Decimal("1")))
    return str(max(cents, 0)).rjust(n, "0")[-n:]


def D(d) -> str:
    return d.strftime("%d%m%Y") if d else " " * 8


def MA(d) -> str:
    return d.strftime("%m%Y") if d else " " * 6


def fatima_pct(v) -> Decimal | None:
    """Fator de proporcionalidade no formato do FATIMA (percentual: 46,12). A concessão guarda a FRAÇÃO (0,4612); valor
    acima de 1 já está em percentual. 100% (integral) = vazio no arquivo."""
    if v in (None, ""):
        return None
    v = Decimal(str(v))
    return (v * 100 if v <= 1 else v).quantize(Decimal("0.001"))


def DEC3(v, n: int) -> str:
    """Número com 3 casas decimais, sem vírgula (n,nnn / nn,nnn / nnn,nnn)."""
    if v in (None, ""):
        return " " * n
    return str(int((Decimal(str(v)) * 1000).quantize(Decimal("1")))).rjust(n)[-n:]


def _months(d: date, k: int) -> date:
    m = d.month - 1 + k
    return date(d.year + m // 12, m % 12 + 1, 1)


# ------------------------------------------------------------------ dados da concessão
def suggested_modality(c) -> str:
    """Modalidade do leiaute (01–09) a partir da modalidade do SIST, da regra e de proventos proporcionais."""
    text = _plain(f"{c.legal_basis} {c.analysis.get('regra', '')}")
    # CF art. 40, § 1º, III, "b" (redação da EC 20/41) = voluntária por idade com proventos PROPORCIONAIS
    age_prop = re.search(r"\bIII\W{0,6}(ALINEA\W{0,6})?\W?B\b", text) is not None
    prop = age_prop or any(p.proportionality and fatima_pct(p.proportionality) < 100 for p in c.parcels.all()) or "PROPORC" in text \
        or (c.calculation.get("fator") not in (None, "", "1", 1) and Decimal(str(c.calculation.get("fator"))) < 1)
    if c.modality == Modality.COMPULSORIA:
        return "05" if prop else "04"
    if c.modality == Modality.INCAPACIDADE:
        return "07" if prop else "06"
    if c.modality in (Modality.PROFESSOR, Modality.ESPECIAL_RISCO, Modality.ESPECIAL_INSALUBRE):
        return "02"
    if "REDUTOR" in text or ("ART. 2" in text and "EC 41" in text and "REDU" in text):
        return "09"
    if age_prop:
        return "03"
    if c.modality == Modality.IDADE:
        return "03" if prop else "01"
    if c.modality == Modality.TEMPO_CONTRIBUICAO:
        return "08" if prop else "01"
    return ""


def _context(c) -> tuple[str, list[str]]:
    """Chave das tabelas (posições 1-39) e o que impede a geração."""
    inst, link = c.institution, c.link
    missing = []
    if not inst.sigfis_code:
        missing.append("Código SIGFIS da unidade gestora (Administração › Instituição).")
    if link is None:
        missing.append("Vínculo do servidor (órgão e matrícula).")
    elif not link.organ.sigfis_code:
        missing.append(f"Código SIGFIS do órgão {link.organ.name} (Cadastros › Órgãos).")
    elif not link.registration:
        missing.append("Matrícula do servidor.")
    process = (c.process.external_number or c.process.code) if c.process_id else ""
    if not process:
        missing.append("Número do processo administrativo.")
    if missing:
        return "", missing
    key = (N(inst.sigfis_code, 4) + N(link.organ.sigfis_code, 4) + AN(link.registration, 10) + "1"
           + AN(process, 20))
    assert len(key) == 39
    return key, []


def _address(person):
    return person.addresses.filter(valid_to__isnull=True).order_by("-valid_from").first()


def ato_apos(c, key: str, warnings: list) -> str:
    p, link = c.person, c.link
    a = _address(p)
    country = (a.country if a else "") or "Brasil"
    br = country.strip().upper() in ("BRASIL", "BRAZIL")
    mod = c.tce_modality or suggested_modality(c)
    if not mod:
        warnings.append("Modalidade do TCE não identificada: informe em 'Dados complementares da Deliberação 260'.")
    voluntary = mod in ("01", "02", "03", "08", "09")
    ref = c.validity_date
    remu = [x for x in c.parcels.all() if x.kind == "REMUNERACAO" and x.in_reference]
    ult_value = sum((x.amount for x in remu), Decimal("0")) if remu else c.calculation.get("ultima_remuneracao")
    if not remu and not ult_value:
        warnings.append("Última remuneração sem parcelas (UltRemun.txt não será gerado).")
    fator = c.calculation.get("fator") if mod in ("03", "05", "07", "08") else None
    invalid = mod in ("06", "07")
    line = (
        key + AN(p.name, 100) + AN(a.street if a else "", 50) + N(a.number if a else "", 6)
        + AN(a.complement if a else "", 50) + AN(a.city if a else "", 30) + AN(country, 20)
        + AN(a.uf if a and br else "", 2) + AN(only_digits(a.cep) if a and br else "", 8)
        + {2: "1", 1: "2"}.get(p.sex, " ") + D(p.birth_date) + N(p.cpf, 11)
        + AN(link.class_level, 50) + AN(link.workplace.name if link.workplace_id else link.organ.name, 50)
        + N(link.admission_form, 1) + D(link.ente_start) + D(link.statutory_since or link.position_start)
        + AN((link.initial_position or link.position).name, 50)
        + N(mod, 2)  # Regra (493) dividiria a posição com a Modalidade — ver LEIA-ME
        + AN(c.get_act_nature_display() if c.act_nature else "", 20) + D(c.act_date) + AN(c.act_number, 20)
        + AN(c.legal_basis, 100) + D(c.request_date if voluntary else None) + D(c.publication_date)
        + AN(c.publication_media, 50) + N(c.validity_class, 1)
        + D(c.validity_date if c.validity_class in (4, 5, 6) else None)
        + AN(c.validity_legal_basis, 100) + AN(c.calculation.get("validade_outros", ""), 100)
        + MA(_months(ref, -1) if ref else None) + V(ult_value)
        + V(c.calculation.get("media80") or c.calculation.get("media100") or 0) + DEC3(fator, 5)
        + MA(_months(ref, 1) if ref else None) + V(c.total)
        + N(c.invalidity_cause if invalid else "", 1) + N(c.cid if invalid else "", 6)
        + AN(c.calculation.get("dispositivo_invalidez", "") if invalid else "", 100)
        + D(c.medical_report_date if invalid else None)
        + N(c.calculation.get("incapacidade_tipo", "") if invalid else "", 1)
        + AN(c.judicial_process if c.judicial else "", 20) + AN(c.calculation.get("comarca", "") if c.judicial else "", 20)
    )
    assert len(line) == 1138, len(line)
    return line


def _time_lines(c, key: str, warnings: list) -> tuple[list[str], list[str], list[str]]:
    """TempServAntes / TempServApos / DemMagis a partir dos períodos apurados (averbações + vínculo)."""
    from apps.previdencia.tempo import PersonTime

    on = (c.validity_date - timedelta(days=1)) if c.validity_date else date.today()
    pt = PersonTime(c.person, reference_link=c.link)
    admission = c.link.ente_start
    before, after, magis = [], [], []
    for per in sorted(pt.periods, key=lambda x: x.start):
        days = per.net_days(on)
        if days <= 0:
            continue
        end = per.end_on(on)
        row = key + D(per.start) + D(end) + AN(per.nature, 2) + N(days, 6) + ("1" if per.special else "0")
        assert len(row) == 64
        (before if per.start < admission and per.source_id != str(c.link_id) else after).append(row)
        if c.modality == Modality.PROFESSOR and per.magisterio:
            m = (key + D(per.start) + D(end) + AN(per.nature, 2) + N(per.gross_days(on), 6)
                 + N(per.deducted_days(on), 6) + N(0, 6) + AN(c.link.position.name if per.source_id == str(c.link_id)
                                                             else per.label, 50)
                 + AN(c.link.organ.name if per.source_id == str(c.link_id) else "", 50) + "1" + N(days, 6))
            assert len(m) == 182
            magis.append(m)
        for w in per.warnings:
            if w not in warnings:
                warnings.append(w)
    return before, after, magis


def _absences(c, key: str) -> list[str]:
    from apps.employment.models import EventType

    base = {EventType.FALTAS: 1, EventType.LICENCA: 4, EventType.AFASTAMENTO: 4, EventType.SUSPENSAO: 7,
            EventType.DISPONIBILIDADE: 10, EventType.OUTROS: 13}
    totals: dict[tuple[int, str], int] = {}
    for ev in c.link.events.filter(counts_as_service=False):
        first = base.get(ev.event_type)
        if first is None:
            continue
        if ev.event_type == EventType.LICENCA and ev.with_pay:
            first = 13  # licença remunerada que não conta = "outros"
        code = first + (0 if ev.start_date < EC20 else 1 if ev.start_date <= EC41 else 2)
        days = ev.days or ((ev.end_date or ev.start_date) - ev.start_date).days + 1
        k = (code, "1" if ev.contributed else "0")
        totals[k] = totals.get(k, 0) + days
    return [key + f"{code:02d}" + contrib + N(days, 6) for (code, contrib), days in sorted(totals.items())]


def _pct_or_blank(v):
    p = fatima_pct(v)
    return p if p is not None and p < 100 else None


def _parcel_lines(c, key: str, kind: str) -> list[str]:
    out = []
    for x in c.parcels.filter(kind=kind).order_by("created_at", "id"):
        if kind == "REMUNERACAO":
            row = key + AN(x.name, 20) + AN(x.legal_basis, 100) + AN(x.correlation, 10) + DEC3(x.percent, 6) + V(x.amount)
            assert len(row) == 191
        else:
            row = (key + AN(x.name, 20) + AN(x.legal_basis, 100) + AN(x.correlation, 10)
                   + DEC3(_pct_or_blank(x.proportionality), 5) + DEC3(x.percent, 6) + V(x.amount))
            assert len(row) == 196
        out.append(row)
    return out


def _parse_date(v):
    if isinstance(v, date):
        return v
    try:
        return date.fromisoformat(str(v)[:10])
    except ValueError:
        return None


def build(c) -> dict:
    """{arquivos: {nome: texto}, avisos: [...], faltando: [...]} — `faltando` impede gerar."""
    from apps.previdencia.models import ContributionSalary
    from apps.previdencia.services import salcontr_txt

    if c.kind != "APOSENTADORIA":
        raise BusinessRuleError("Por enquanto os arquivos da Deliberação 260 são gerados para aposentadoria "
                                "(pensão: AtoPensao.txt/Benefic.txt na próxima etapa).")
    key, missing = _context(c)
    for what, ok in (("Data de validade (início do benefício)", c.validity_date), ("Número do ato", c.act_number),
                     ("Data do ato", c.act_date), ("Data de nascimento", c.person.birth_date)):
        if not ok:
            missing.append(f"{what}.")
    if missing:
        return {"arquivos": {}, "avisos": [], "faltando": missing}
    warnings: list[str] = []
    files = {"AtoApos.txt": [ato_apos(c, key, warnings)]}
    before, after, magis = _time_lines(c, key, warnings)
    files["TempServAntes.txt"], files["TempServApos.txt"] = before, after
    files["Afastam.txt"] = _absences(c, key)
    files["FictoFer.txt"] = [key + D(_parse_date(f.get("competencia"))) for f in c.ficto_ferias
                             if _parse_date(f.get("competencia"))]
    files["FictoLic.txt"] = [key + D(_parse_date(f.get("inicio"))) + D(_parse_date(f.get("fim")))
                             + N(f.get("periodos"), 3) + N(f.get("premio_dias"), 4)
                             for f in c.ficto_licencas if _parse_date(f.get("inicio"))]
    files["UltRemun.txt"] = _parcel_lines(c, key, "REMUNERACAO")
    files["Provento.txt"] = _parcel_lines(c, key, "PROVENTO")
    files["DemMagis.txt"] = magis
    files["Acumula.txt"] = [key + AN(a.get("orgao"), 50) + AN(a.get("matricula"), 10) + AN(a.get("municipio"), 30)
                            + AN(a.get("cargo"), 50) for a in c.acumulacoes if a.get("orgao")]
    if ContributionSalary.objects.filter(person=c.person, competence__gte=date(1994, 7, 1)).exists():
        files["SalContr.txt"] = salcontr_txt(
            c.person, unidade_gestora=c.institution.sigfis_code, orgao=c.link.organ.sigfis_code,
            matricula=c.link.registration, processo=(c.process.external_number or c.process.code)).rstrip("\r\n").split("\r\n")
    else:
        warnings.append("Sem salários de contribuição: SalContr.txt não gerado (obrigatório na fixação pela média).")
    if not files["Provento.txt"]:
        warnings.append("Sem parcelas de proventos: Provento.txt não gerado (obrigatório na fixação por parcelas).")
    if c.modality == Modality.PROFESSOR and not magis:
        warnings.append("Aposentadoria de professor sem períodos de magistério: DemMagis.txt não gerado.")
    texts = {name: "\r\n".join(files[name]) + "\r\n" for name in ORDER if files.get(name)}
    return {"arquivos": texts, "avisos": warnings, "faltando": []}


def zip_bytes(c) -> tuple[bytes, str, dict]:
    data = build(c)
    if data["faltando"]:
        raise BusinessRuleError("Falta para gerar os arquivos da Deliberação 260: " + " ".join(data["faltando"]))
    name = f"Deliberacao260_{c.process.code.replace('/', '-')}"
    readme = [
        "Arquivos de importação — Deliberação TCE-RJ 260/2013 (leiaute de 2014, servidores civis)",
        f"Processo {c.process.code} — {c.get_kind_display()} — {c.person.name}",
        "",
        "Ordem de importação no SIGFIS: " + ", ".join(n for n in ORDER if n in data["arquivos"]),
        "",
        "AVISOS DESTE PROCESSO:",
        *([f"- {w}" for w in data["avisos"]] or ["- nenhum"]),
        "",
        "PONTOS DO DOCUMENTO OFICIAL A CONFIRMAR COM O TCE-RJ:",
        *[f"- {t}" for t in TO_CONFIRM],
        "",
        "Codificação: Latin-1 (ISO-8859-1), linhas terminadas em CR+LF.",
    ]
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        for fname, text in data["arquivos"].items():
            z.writestr(f"{name}/{fname}", text.encode(ENCODING))
        z.writestr(f"{name}/LEIA-ME.txt", ("\r\n".join(readme) + "\r\n").encode(ENCODING, "replace"))
    return buf.getvalue(), f"{name}.zip", data


# ------------------------------------------------------------------ completar o que falta para gerar
def link_info(c) -> dict:
    """Vínculo atual da concessão, vínculos da pessoa, órgãos e a sugestão tirada da leitura do processo."""
    from apps.cadastros.models import Organ
    from apps.employment.models import EmploymentLink
    from apps.leitura.models import ReadingJob
    from apps.leitura.services import _value

    sug = {}
    job = ReadingJob.objects.filter(concession=c).order_by("-created_at").first()
    if job is not None:
        sug = {"matricula": _value(job, "vinculo.matricula"), "cargo": _value(job, "vinculo.cargo"),
               "admissao": str(_date_or_none(_value(job, "vinculo.data_admissao")) or ""),
               "nivel": _value(job, "vinculo.carreira_nivel")}
    links = EmploymentLink.objects.filter(person=c.person).select_related("organ", "position")
    return {
        "atual": (f"{c.link.registration} · {c.link.position.name} · {c.link.organ.name}" if c.link_id else ""),
        "opcoes": [{"id": str(lk.pk), "rotulo": f"{lk.registration} · {lk.position.name} · {lk.organ.name}"} for lk in links],
        "orgaos": [{"id": str(o.pk), "nome": o.name, "sigfis": o.sigfis_code}
                   for o in Organ.objects.filter(institution=c.institution).order_by("name")],
        "sugestao": sug, "sigfis_ug": c.institution.sigfis_code, "sigfis_ug_sugerido": _suggest_ug(c.institution),
    }


def _plain(v: str) -> str:
    import unicodedata

    return " ".join(unicodedata.normalize("NFKD", v or "").encode("ascii", "ignore").decode().upper().split())


def _suggest_ug(inst) -> dict:
    """Código SIGFIS da unidade gestora: o RPPS costuma estar cadastrado também como ÓRGÃO (com o código do TCE).
    Sugere o código do órgão com o mesmo nome (ou sigla) da instituição; só sugere — a equipe confirma."""
    from apps.cadastros.models import Organ

    stop = {"DE", "DA", "DO", "DAS", "DOS", "E", "-"}
    words = {w for w in _plain(inst.name).split() if w not in stop}
    short = _plain(getattr(inst, "short_name", ""))
    for o in Organ.objects.filter(institution=inst).exclude(sigfis_code=""):
        ow = {w for w in _plain(o.name).split() if w not in stop}
        if (short and short in ow) or (words and ow and len(words & ow) >= 0.8 * max(len(words), len(ow))):
            return {"codigo": o.sigfis_code, "origem": f"código do órgão {o.name} (Cadastros › Órgãos)"}
    return {}


def _date_or_none(v):
    from apps.leitura.services import _date

    return _date(v) if v else None


def attach_link(c, user, data: dict) -> None:
    """Liga a concessão a um vínculo da pessoa (existente ou novo, já encerrado pela aposentadoria)."""
    from datetime import timedelta

    from apps.audit.services import log_event
    from apps.cadastros.models import Organ, Position
    from apps.core.exceptions import BusinessRuleError
    from apps.employment.models import EmploymentLink

    if data.get("vinculo"):
        link = EmploymentLink.objects.filter(person=c.person, pk=data["vinculo"]).first()
        if link is None:
            raise BusinessRuleError("Vínculo não encontrado para esta pessoa.")
    else:
        organ = Organ.objects.filter(institution=c.institution, pk=data.get("orgao") or None).first()
        reg = "".join(ch for ch in str(data.get("matricula") or "") if ch.isalnum())[:20]
        cargo = str(data.get("cargo") or "").strip().upper()[:150]
        adm = _date_or_none(str(data.get("admissao") or ""))
        if organ is None or not reg or not cargo or adm is None:
            raise BusinessRuleError("Informe o órgão, a matrícula, o cargo e a data de admissão.")
        if EmploymentLink.objects.filter(institution=c.institution, organ=organ, registration=reg).exists():
            raise BusinessRuleError(f"Já existe vínculo com a matrícula {reg} neste órgão: escolha-o na lista.")
        pos = Position.objects.filter(institution=c.institution, name__iexact=cargo).first() or \
            Position.objects.create(institution=c.institution, name=cargo)
        end = (c.validity_date - timedelta(days=1)) if c.validity_date else adm
        link = EmploymentLink.objects.create(
            institution=c.institution, person=c.person, organ=organ, position=pos, registration=reg,
            public_service_start=adm, ente_start=adm, position_start=adm, career_start=adm,
            class_level=str(data.get("nivel") or "")[:50], segment=data.get("massa") or "PREVIDENCIARIO",
            status="APOSENTADO", end_date=end, end_reason=f"Aposentadoria — processo {c.process.code}"[:255],
            notes="Incluído para a Deliberação 260 (dados do processo conferidos pela equipe).")
        log_event("CREATE", module="cadastro.vinculos", obj=link, object_repr=f"Vínculo {reg} — {c.person.name}")
    old = str(c.link_id or "")
    c.link = link
    c.save(update_fields=["link", "updated_at"])
    log_event("UPDATE", module="concessao.tce", obj=c, object_repr=f"Vínculo da concessão — {c.process.code}",
              old={"vinculo": old}, new={"vinculo": str(link.pk)})


# ------------------------------------------------------------------ última remuneração (UltRemun) pelo contracheque
# rubricas que NÃO são remuneração permanente do cargo (eventuais): ficam desmarcadas na sugestão
EVENTUAL = re.compile(r"FERIAS|1/3|13|DECIMO|ADIANT|ABONO|DIFEREN|RETRO|FAMILIA|AUXILIO|HORA EXTRA|SUBSTITUI|BASE|MARGEM")


def active_payslips(c) -> list[dict]:
    """Contracheques da época de ATIVIDADE lidos no processo (o último é a última remuneração no cargo efetivo)."""
    from apps.leitura.models import JobStatus, ReadingJob
    from apps.leitura.services import _money, documents, is_active_payslip

    jobs = ReadingJob.objects.filter(institution=c.institution, person=c.person).exclude(status=JobStatus.DESCARTADO)
    out = []
    for job in jobs.order_by("-created_at"):
        for _, d in documents(job):
            if d.get("uso") != "atividade" and not is_active_payslip(d):
                continue
            get = {x["chave"]: x["valor"] for x in d.get("campos", [])}
            rubs = [{"codigo": r.get("codigo", ""), "descricao": (r.get("descricao") or "").strip(),
                     "valor": str(_money(r.get("valor")) or ""),
                     "sugerido": bool((r.get("descricao") or "").strip()) and not EVENTUAL.search(_plain(r.get("descricao")))}
                    for r in d.get("rubricas", []) if r.get("natureza") == "provento" and _money(r.get("valor"))]
            base = next((str(_money(r["valor"])) for r in d.get("rubricas", [])
                         if re.search(r"BASE PRE|BASE RPPS|BASE PREV", _plain(r.get("descricao")))), "")
            out.append({"documento": d["id"], "pagina": d.get("pagina_inicial"), "leitura": str(job.pk),
                        "arquivo": d["id"].split(":")[0], "competencia": get.get("contracheque.competencia", ""),
                        "total_proventos": get.get("contracheque.total_proventos", ""), "base_previdencia": base,
                        "rubricas": rubs})
        if out:
            break
    # o OCR às vezes perde a descrição: usa a do mesmo código em outro contracheque; e avisa quando as rubricas
    # lidas não somam o total de proventos (alguma linha não foi lida)
    names = {r["codigo"]: r["descricao"] for x in out for r in x["rubricas"] if r["codigo"] and r["descricao"]}
    for x in out:
        for r in x["rubricas"]:
            if not r["descricao"] and names.get(r["codigo"]):
                r["descricao"] = names[r["codigo"]]
                r["sugerido"] = not EVENTUAL.search(_plain(r["descricao"]))
        soma = sum((Decimal(r["valor"]) for r in x["rubricas"]), Decimal("0"))
        total = _money(x["total_proventos"]) if x["total_proventos"] else None
        x["soma_rubricas"] = str(soma)
        x["incompleto"] = total is not None and Decimal(str(total)) != soma
    return sorted(out, key=lambda x: x["pagina"] or 0, reverse=True)


def set_last_remuneration(c, user, rows: list, origin: str = "", competence: str = "") -> int:
    """Grava as parcelas da última remuneração (quadro REMUNERACAO = UltRemun.txt). Em concessão vinda de processo
    digitalizado (ou sem parcelas) substitui as anteriores; numa concessão calculada pelo SIST, as parcelas já foram
    fixadas na assinatura e não são trocadas por aqui."""
    from apps.audit.services import log_event

    from .models import Parcel

    old = list(c.parcels.filter(kind="REMUNERACAO").values("name", "amount"))
    if old and c.analysis.get("origem") != "PROCESSO_DIGITALIZADO":
        raise BusinessRuleError("Esta concessão já tem a remuneração fixada no cálculo (não é alterada por aqui).")
    clean = []
    for r in rows or []:
        name = str(r.get("nome") or "").strip()
        try:
            amount = Decimal(str(r.get("valor") or "").replace(".", "").replace(",", ".")) if "," in str(r.get("valor") or "") \
                else Decimal(str(r.get("valor") or ""))
        except (InvalidOperation, ValueError):
            raise BusinessRuleError(f"Valor inválido na parcela {name or '(sem nome)'}.")
        if not name or amount <= 0:
            raise BusinessRuleError("Cada parcela precisa de nome e valor maior que zero.")
        clean.append((name[:60], str(r.get("fundamentacao") or "").strip()[:100], str(r.get("correlacao") or "").strip()[:40],
                      amount.quantize(Decimal("0.01"))))
    if not clean:
        raise BusinessRuleError("Marque ao menos uma parcela.")
    if re.fullmatch(r"\d{4}-\d{2}", competence or ""):
        c.del260_extra = {**(c.del260_extra or {}), "ultima_remuneracao_competencia": competence}
        c.save(update_fields=["del260_extra", "updated_at"])
    c.parcels.filter(kind="REMUNERACAO").delete()
    for name, basis, corr, amount in clean:
        Parcel.objects.create(institution=c.institution, concession=c, kind="REMUNERACAO", name=name, legal_basis=basis,
                              correlation=corr, amount=amount, in_reference=True)
    log_event("UPDATE", module="concessao.tce", obj=c, object_repr=f"Última remuneração (UltRemun) — {c.process.code}",
              old={"parcelas": [{"nome": o["name"], "valor": str(o["amount"])} for o in old]},
              new={"parcelas": [{"nome": n, "valor": str(a)} for n, _, _, a in clean], "origem": origin[:200]})
    return len(clean)


# ------------------------------------------------------------------ preencher a Deliberação com o que a leitura achou
CORRELATIONS = [(r"VENCIMENTO|SALARIO BASE|SUBSIDIO", "Vencimento"), (r"TRIENIO|ANUENIO|QUINQUENIO|ADICIONAL.{0,6}TEMPO|ATS", "ATS"),
                (r"GRATIF", "Gratificação"), (r"FUNCAO|FG\b|CARGO EM COMISSAO", "Função"), (r"ADICIONAL", "Adicional"),
                (r"VANTAGEM PESSOAL|VPNI", "Vantagem pessoal"), (r"MEDIA|UNICA", "Média"), (r"COMPLEMENTO", "Complemento")]


def _correlation(name: str) -> str:
    n = _plain(name)
    return next((c for rx, c in CORRELATIONS if re.search(rx, n)), "Outros")


SINGLE_PARCEL = re.compile(r"PROVENTOS \(VALOR ATUAL\)|PARCELA UNICA|PROVENTOS? INTEGRA")


def discriminate_integral(c, user=None) -> int:
    """Portaria por INTEGRALIDADE: os proventos são discriminados com as parcelas da última remuneração que integram a
    remuneração de referência (cada uma com a sua fundamentação e correlação). Pela MÉDIA fica a "Parcela Única
    (MÉDIA)". Só troca quando há UMA parcela genérica e a concessão veio de processo digitalizado."""
    from apps.audit.services import log_event

    from .models import Parcel

    if not c.integralidade or c.analysis.get("origem") != "PROCESSO_DIGITALIZADO":
        return 0
    prov = list(c.parcels.filter(kind="PROVENTO"))
    if len(prov) > 1 or (prov and not SINGLE_PARCEL.search(_plain(prov[0].name))):
        return 0
    rem = list(c.parcels.filter(kind="REMUNERACAO", in_reference=True).order_by("created_at", "id"))
    if not rem:
        return 0
    for p in prov:
        p.delete()
    for r in rem:
        Parcel.objects.create(institution=c.institution, concession=c, kind="PROVENTO", name=r.name, legal_basis=r.legal_basis,
                              correlation=r.correlation or _correlation(r.name), percent=r.percent, amount=r.amount)
    log_event("UPDATE", module="concessao.tce", obj=c, object_repr=f"Proventos por integralidade discriminados — {c.process.code}",
              extra={"parcelas": [r.name for r in rem]})
    return len(rem)


def _sel_money(v) -> Decimal | None:
    s = str(v or "").strip().replace("R$", "").replace(" ", "")
    if not s:
        return None
    try:
        return Decimal(s.replace(".", "").replace(",", ".")) if "," in s else Decimal(s)
    except Exception:
        return None


def from_selections(c, job, user=None) -> list[str]:
    """Leva para a concessão o que a equipe ESCOLHEU na remessa da Deliberação 260 (busca nos documentos, com a origem
    de cada dado): dados do ato e da validade, forma de admissão, salários mês a mês (100%), média, última remuneração,
    fator de proporcionalidade e acumulação. Só completa o que está VAZIO (forma de admissão: a escolha da remessa vale)."""
    from apps.employment.models import AdmissionForm
    from apps.leitura.busca import _rubric, cell_value
    from apps.previdencia.models import ContributionSalary

    from .models import ActNature, ValidityClass

    sel = job.selections or {}
    if not sel:
        return []

    def val(key):
        v = sel.get(key)
        return v.get("valor") if isinstance(v, dict) else None

    def dt(key):
        v = str(val(key) or "")
        try:
            return date.fromisoformat(v[:10]) if len(v) >= 10 else None
        except ValueError:
            return None

    done, fields, extra = [], [], dict(c.del260_extra or {})
    # Passo 1 — ato, publicação, validade, requerimento, legislação, decisão judicial
    for attr, key, label in (("act_date", "ato.data", "Data do ato"), ("publication_date", "ato.publicacao", "Data da publicação"),
                             ("request_date", "requerimento.data", "Data do requerimento")):
        d = dt(key)
        if d and not getattr(c, attr):
            setattr(c, attr, d)
            fields.append(attr)
            done.append(f"{label}: {d:%d/%m/%Y} (remessa)")
    for attr, key, label, n in (("act_number", "ato.numero", "Nº do ato", 30), ("publication_media", "ato.meio_publicacao", "Meio de publicação", 150),
                                ("local_legal_basis", "ato.legislacao_local", "Legislação local", 255)):
        v = str(val(key) or "").strip()
        if v and not getattr(c, attr):
            setattr(c, attr, v[:n])
            fields.append(attr)
            done.append(f"{label}: {v[:n]} (remessa)")
    nat = {x.label.lower(): x.value for x in ActNature}.get(str(val("ato.natureza") or "").lower())
    if nat and not c.act_nature:
        c.act_nature = nat
        fields.append("act_nature")
        done.append(f"Natureza do ato: {val('ato.natureza')} (remessa)")
    # data de validade = data da publicação (memorial), salvo escolha diferente na remessa
    vd = dt("ato.vigencia") or (c.publication_date if val("ato.classificacao_validade") in (None, "", "Data da publicação") else None)
    if vd and not c.validity_date:
        c.validity_date = vd
        fields.append("validity_date")
        done.append(f"Data de validade: {vd:%d/%m/%Y} (remessa)")
    vc = {x.label.lower(): x.value for x in ValidityClass}.get(str(val("ato.classificacao_validade") or "").lower())
    if not vc and c.validity_date and c.publication_date == c.validity_date:
        vc = ValidityClass.PUBLICACAO
    if vc and not c.validity_class:
        c.validity_class = vc
        fields.append("validity_class")
        done.append(f"Classificação da data de validade: {ValidityClass(vc).label}")
    if val("ato.decisao_judicial") == "SIM" and not c.judicial:
        c.judicial = True
        fields.append("judicial")
        done.append("Decorre de decisão judicial: sim (remessa) — informe o nº do processo judicial")
    if val("proventos.refixacao") in ("SIM", "NAO") and "refixacao" not in extra:
        extra["refixacao"] = val("proventos.refixacao") == "SIM"
        done.append(f"Refixação posterior à validade: {'sim' if extra['refixacao'] else 'não'} (remessa)")
    if fields:
        c.save(update_fields=fields + ["updated_at"])
    # forma de admissão do vínculo (a escolha da remessa vale: o padrão do cadastro é "Concurso público")
    form = {"concurso público": AdmissionForm.CONCURSO, "contrato temporário": AdmissionForm.CONTRATO_TEMPORARIO,
            "contrato por prazo indeterminado": AdmissionForm.CONTRATO_INDETERMINADO,
            "nomeação direta sem concurso público": AdmissionForm.NOMEACAO_DIRETA}.get(str(val("vinculo.forma_admissao") or "").lower())
    if form and c.link_id and c.link.admission_form != form:
        c.link.admission_form = form
        c.link.save(update_fields=["admission_form", "updated_at"])
        done.append(f"Forma de admissão: {AdmissionForm(form).label} (remessa)")
    # Passo 4 — salários mês a mês (TODOS) e média
    grid = sel.get("salarios") or {}
    if grid:
        have = set(ContributionSalary.objects.filter(person=c.person, regime="RPPS").values_list("competence", flat=True))
        label = (c.link.organ.name if c.link_id else "")[:150]
        new = []
        for comp, cell in sorted(grid.items()):
            if not cell:
                continue
            y, m = (int(x) for x in comp.split("-"))
            d = date(y, m, 1)
            amount = cell_value(cell)[0]
            if d in have or not amount:
                continue
            new.append(ContributionSalary(institution=c.institution, person=c.person, competence=d, regime="RPPS",
                                          source_label=label, amount=amount, origin="IMPORTACAO"))
        ContributionSalary.objects.bulk_create(new)
        if new:
            done.append(f"Salários de contribuição: {len(new)} competência(s) da remessa")
    media = _sel_money(val("calculo.media"))
    if media and not extra.get("media"):
        extra["media"] = str(media)
        done.append(f"Média dos salários: R$ {media} (remessa)")
    # Passo 3 — última remuneração (rubricas escolhidas na remessa)
    rubs = [p for p in (_rubric(r.get("trecho", "")) for r in sel.get("ultima.rubricas") or []) if p]
    if rubs and not c.parcels.filter(kind="REMUNERACAO").exists():
        comp = str(val("ultima.competencia") or "")[:7]
        rows = [{"nome": n, "valor": str(v), "fundamentacao": "", "correlacao": _correlation(n)} for n, v in rubs]
        c.del260_extra = extra
        c.save(update_fields=["del260_extra", "updated_at"])
        set_last_remuneration(c, user, rows, "rubricas escolhidas na remessa", comp)
        c.refresh_from_db()
        extra = dict(c.del260_extra or {})
        done.append(f"Última remuneração: {len(rows)} parcela(s) da remessa")
    # Passo 5 — fator de proporcionalidade (planilha de proventos da remessa: provento ÷ base × 100)
    if val("ato.fundamentacao_fatima") and grid:
        from apps.leitura.busca import fatima_factor
        from apps.leitura.planilha import calculate

        try:
            factor = fatima_factor(calculate(job))
        except Exception:
            factor = None
        if factor is not None:
            for p in c.parcels.filter(kind="PROVENTO", proportionality__isnull=True):
                p.proportionality = (factor / 100).quantize(Decimal("0.000001"))  # fração (0,461280)
                p.save(update_fields=["proportionality", "updated_at"])
                done.append(f"Fator de proporcionalidade: {factor}% na parcela {p.name}")
    # Passo 6 — acumulação
    acc = val("acumulacao")
    if acc == "NAO" and not c.acumulacoes and not extra.get("sem_acumulacao"):
        extra["sem_acumulacao"] = True
        done.append("Acumulação: não há (remessa)")
    elif acc == "SIM" and not c.acumulacoes:
        from apps.leitura.busca import acumula_fields

        rows = [f for f in (acumula_fields(r.get("trecho", "")) for r in sel.get("acumulacao.vinculos") or []) if f]
        c.acumulacoes = rows[:5] or [{"orgao": "", "matricula": "", "municipio": "", "cargo": ""}]
        c.save(update_fields=["acumulacoes", "updated_at"])
        done.append("Acumulação: outro vínculo da remessa" if rows
                    else "Acumulação: declarada na remessa — complete órgão, matrícula, ente e cargo")
    c.del260_extra = extra
    c.save(update_fields=["del260_extra", "updated_at"])
    return done


def prefill_from_reading(c, user=None) -> list[str]:
    """Preenche o que estiver VAZIO na Deliberação 260 com os dados do processo lido (nada é sobrescrito):
    última remuneração (contracheque da atividade), média e fator (memória de cálculo), salários de contribuição
    (tabela do histórico em PDF digital), proventos em parcela única, acumulação (declaração) e a data de validade.
    Devolve o que foi preenchido — a equipe só confere nos passos."""
    from apps.audit.services import log_event
    from apps.leitura.models import ReadingJob
    from apps.leitura.services import _fields, accumulation_hint, documents
    from apps.previdencia.models import ContributionSalary

    from .del260_review import _reading_job

    jid = _reading_job(c)
    if not jid:
        return []
    job = ReadingJob.objects.get(pk=jid)
    done = from_selections(c, job, user)  # o que a equipe escolheu na remessa (busca) vem primeiro
    c.refresh_from_db()
    extra, calc = dict(c.del260_extra or {}), dict(c.calculation or {})

    def first(key):
        vals = [x for _, d, x in _fields(job, key) if d.get("uso") != "atividade"]
        conf = [x for x in vals if x["confirmado"]]
        return (conf or vals or [{}])[0].get("valor", "")

    # Passo 3 — última remuneração: o contracheque da atividade mais recente com as rubricas lidas por inteiro
    if not c.parcels.filter(kind="REMUNERACAO").exists():
        cheques = [x for x in active_payslips(c) if x["rubricas"]]
        cheques.sort(key=lambda x: (not x["incompleto"], x["competencia"] or "", x["pagina"] or 0), reverse=True)
        if cheques:
            ch = cheques[0]
            ref = (f"Contracheque {ch['competencia'][5:]}/{ch['competencia'][:4]}" if ch["competencia"]
                   else f"Contracheque fls. {ch['pagina']}")
            rows = [{"nome": r["descricao"] or f"Rubrica {r['codigo']}", "valor": r["valor"], "fundamentacao": ref,
                     "correlacao": _correlation(r["descricao"])} for r in ch["rubricas"] if r["sugerido"]]
            if rows:
                set_last_remuneration(c, user, rows, f"contracheque da atividade, fls. {ch['pagina']}", ch["competencia"])
                extra = dict(c.del260_extra or {})
                done.append(f"Última remuneração: {len(rows)} parcela(s) do contracheque de fls. {ch['pagina']}")
    # Passo 4 — média e fator (memória de cálculo)
    media, fator = first("calculo.media"), first("calculo.fator")
    if media and not (calc.get("media80") or calc.get("media100") or extra.get("media")):
        extra["media"] = str(media)
        done.append(f"Média dos salários: R$ {media}")
    if fator and calc.get("fator") in (None, ""):
        calc["fator"] = str(fator)
        done.append(f"Fator de proporcionalidade: {fator}")
    # Passo 4 — salários de contribuição (só de PDF digital: tabela lida por OCR fica para a planilha)
    sal = [(d, r) for _, d in documents(job) for r in d.get("salarios", []) if not d.get("salarios_ocr")]
    if sal:
        have = set(ContributionSalary.objects.filter(person=c.person).values_list("competence", flat=True))
        label = (c.link.organ.name if c.link_id else "")[:150]
        new = []
        for d, r in sal:
            comp = date(int(r["competencia"][:4]), int(r["competencia"][5:7]), 1)
            if comp not in have and r["valor"]:
                new.append(ContributionSalary(institution=c.institution, person=c.person, competence=comp, regime="RPPS",
                                              source_label=label, amount=Decimal(str(r["valor"])), origin="IMPORTACAO"))
                have.add(comp)
        ContributionSalary.objects.bulk_create(new)
        if new:
            done.append(f"Salários de contribuição: {len(new)} competência(s) da tabela do processo")
    # Passo 5 — INTEGRALIDADE: os proventos são a última remuneração, discriminada parcela por parcela (as que integram)
    n = discriminate_integral(c, user)
    if n:
        done.append(f"Proventos por integralidade: {n} parcela(s) da última remuneração")
    # Passo 5 — proventos pela média = "Parcela Única (MÉDIA)" (manual FATIMA II-16)
    for p in c.parcels.filter(kind="PROVENTO"):
        changed = []
        if not c.integralidade and p.name == "Proventos (valor atual)":
            p.name, p.correlation = "Parcela Única (MÉDIA)", "Média"
            changed.append("nome")
        if not p.legal_basis and c.legal_basis:
            p.legal_basis = c.legal_basis[:100]
            changed.append("fundamentação")
        if not p.correlation:
            p.correlation = _correlation(p.name)
            changed.append("correlação")
        if changed:
            p.save()
            done.append(f"Proventos: {', '.join(changed)} da parcela {p.name}")
    # Passo 7 — acumulação pela declaração do servidor
    if not c.acumulacoes and not extra.get("sem_acumulacao"):
        hint = accumulation_hint(job, c.link.registration if c.link_id else "")
        if hint.get("pagina") and not hint.get("acumula"):
            extra["sem_acumulacao"] = True
            done.append(f"Acumulação: não há (declaração de fls. {hint['pagina']})")
        elif hint.get("acumula"):
            c.acumulacoes = ([{"orgao": "", "matricula": m, "municipio": "", "cargo": ""} for m in hint.get("outras_matriculas", [])][:5]
                             or [{"orgao": "", "matricula": "", "municipio": "", "cargo": ""}])
            done.append("Acumulação: declarada pelo servidor — complete órgão, ente e cargo do outro vínculo")
    # Passo 1 — data de validade e legislação local
    if not c.validity_class and c.validity_date and c.publication_date == c.validity_date:
        c.validity_class = 1
        done.append("Classificação da data de validade: data da publicação")
    vig = first("ato.vigencia")
    if not c.validity_legal_basis and vig and c.validity_class == 1:
        c.validity_legal_basis = f"{vig.split(':')[0]} ({c.get_act_nature_display() or 'Ato'} nº {c.act_number})"[:255]
        done.append("Fundamentação da data de validade: " + c.validity_legal_basis)
    if not c.local_legal_basis:
        laws = [m.strip(" ,;") for m in re.findall(r"((?:Lei Complementar|Lei|LC)\s+(?:Municipal\s+)?n?[ºo°.]*\s*[\d./]+(?:\s+de\s+[\d/]+)?)",
                                                    c.legal_basis or "", flags=re.I) if not re.search(r"10\.?887|9\.?717|8\.?213", m)]
        if laws:
            c.local_legal_basis = ", ".join(dict.fromkeys(laws))[:255]
            done.append("Legislação local: " + c.local_legal_basis)
    c.del260_extra, c.calculation = extra, calc
    c.save(update_fields=["del260_extra", "calculation", "acumulacoes", "validity_class", "validity_legal_basis",
                          "local_legal_basis", "updated_at"])
    if done:
        log_event("UPDATE", module="concessao.tce", obj=c, object_repr=f"Deliberação 260 preenchida pela leitura — {c.process.code}",
                  extra={"preenchido": done, "leitura": jid})
    return done
