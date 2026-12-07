"""
CONFIGURAÇÃO DO RPPS para a Deliberação 260 (edição "SIST Deliberação 260", usada por qualquer RPPS do RJ).

Tudo o que muda de um RPPS para outro e que a remessa ao TCE precisa saber, numa tela só
(`/deliberacao260/configuracao`, módulo `concessao.rpps_config`):

1. Dados do RPPS ........ razão social, sigla, ente, CNPJ, cidade/UF e o CÓDIGO SIGFIS (unidade gestora) — chave dos arquivos.
2. Alíquotas ............ contribuição do servidor por vigência (`folha.aliquota_segurado`): converte o DESCONTO da ficha em BASE.
3. Datas do regime ...... início do RPPS (`previdencia.inicio_rpps`: antes = INSS órgão de origem) e reforma local
                          (`previdencia.vigencia_reforma_local`: antes = média dos 80% maiores; "sem reforma" = vazio).
4. Legislação local ..... texto padrão do item "Legislação local" da remessa (`del260.legislacao_local`).
5. Ficha financeira ..... nomes das rubricas de BASE e de DESCONTO previdenciário usados por este RPPS
                          (`del260.termos_base` / `del260.termos_desconto`, um por linha), somados aos que o sistema já conhece.
6. Natureza do tempo .... códigos do FATIMA para o tempo no órgão de origem (`del260.natureza_inss_origem` / `_rpps_origem`).
7. Forma de trabalho ... leitor de documentos e/ou digitação (`del260.forma_trabalho`, ver `digitacao.py`).
8. Fatores de correção .. tabela mensal (CSV competencia;fator), usada na média.
9. Tabelas federais ..... teto do RGPS e salário mínimo (limites mês a mês da média) — carregados pelo sistema.

Configurações sem vigência própria (termos, legislação, natureza, início do RPPS) são gravadas como parâmetro com
vigência a partir de hoje; nova gravação no mesmo dia atualiza a do dia (tudo fica na auditoria).
"""
from datetime import date

from django.db import transaction
from django.utils import timezone

from apps.audit.services import log_event
from apps.core.exceptions import BusinessRuleError

MODULE = "concessao.rpps_config"

INSTITUTION_FIELDS = {"name": "Razão social", "short_name": "Sigla", "ente_name": "Ente federativo", "cnpj": "CNPJ",
                      "city": "Cidade", "uf": "UF", "sigfis_code": "Código SIGFIS (unidade gestora)"}
REQUIRED_FIELDS = ("name", "short_name", "city", "uf", "sigfis_code")

TEXT_KEYS = {
    "legislacao_local": ("del260.legislacao_local", "Legislação local padrão da remessa ao TCE"),
    "termos_base": ("del260.termos_base", "Rubricas de BASE previdenciária da ficha financeira (uma por linha)"),
    "termos_desconto": ("del260.termos_desconto", "Rubricas de DESCONTO previdenciário da ficha financeira (uma por linha)"),
    "natureza_inss_origem": ("del260.natureza_inss_origem", "Natureza do tempo no órgão de origem antes do RPPS (FATIMA)"),
    "natureza_rpps_origem": ("del260.natureza_rpps_origem", "Natureza do tempo no órgão de origem depois do RPPS (FATIMA)"),
}
DEFAULT_NATUREZA = {"natureza_inss_origem": "02", "natureza_rpps_origem": "05"}


# ------------------------------------------------------------------ leitura
def _param(inst, key, default=None):
    from apps.institutions.services import get_parameter

    return get_parameter(inst, key, default=default)


def _exists(inst, key) -> bool:
    from apps.institutions.models import Parameter

    return Parameter.objects.filter(institution=inst, key=key).exists()


def terms(inst, kind: str) -> list[str]:
    """Termos extras do RPPS ('base' ou 'desconto'), já sem acento e em minúsculas (como as linhas lidas)."""
    from apps.leitura.ocr import plain

    raw = _param(inst, TEXT_KEYS[f"termos_{kind}"][0], "") or ""
    return [plain(t).strip() for t in str(raw).splitlines() if len(plain(t).strip()) >= 3]


def natureza(inst, which: str) -> str:
    key = f"natureza_{which}_origem"
    v = str(_param(inst, TEXT_KEYS[key][0], "") or "").strip()
    return v if v.isdigit() and len(v) == 2 else DEFAULT_NATUREZA[key]


def legislacao_local(inst) -> str:
    return str(_param(inst, TEXT_KEYS["legislacao_local"][0], "") or "")


# Forma de admissão sugerida pela data de ingresso (memorial da Deliberação 260): antes do marco = "Nomeação direta sem
# Concurso Público"; a partir dele = "Concurso público". O marco é a data em que o ente instituiu o REGIME ESTATUTÁRIO
# (regime jurídico único): quem entrou antes era celetista e virou estatutário por transformação automática do emprego em
# cargo, sem concurso para o cargo. Barra Mansa: Lei 2.379, de 26/04/1991 (arts. 1º, 3º e 5º) — a mesma data do início
# do RPPS. Ordem: parâmetro del260.marco_concurso > previdencia.inicio_rpps > 05/10/1988 (CF, art. 37, II).
# Contrato temporário/por prazo indeterminado nunca são sugeridos — dependem do ato.
CF88 = date(1988, 10, 5)


def marco_concurso(inst) -> date:
    from .planilha import rpps_start

    return _to_date(_param(inst, "del260.marco_concurso", None)) or rpps_start(inst) or CF88


def forma_admissao_sugerida(inst, ingresso) -> str:
    d = _to_date(ingresso)
    if not d:
        return ""
    return "Nomeação direta sem Concurso Público" if d < marco_concurso(inst) else "Concurso público"


def aviso_forma_admissao(inst, ingresso) -> str:
    """Ingresso entre a CF/88 (concurso obrigatório também para emprego público) e o regime estatutário do ente: a
    sugestão é "nomeação direta", mas o servidor pode ter feito concurso para o emprego — conferir no ato de admissão."""
    d, marco = _to_date(ingresso), marco_concurso(inst)
    if d and CF88 <= d < marco:
        return (f"Ingresso entre 05/10/1988 e {marco:%d/%m/%Y}: depois da CF/88 a admissão exigia concurso também para "
                "emprego público — confira no ato/ficha funcional se houve concurso antes de aceitar a sugestão.")
    return ""


def status(inst) -> dict:
    """Situação de cada parte da configuração ("ok" = pronta) e os valores atuais."""
    from django.db.models import Count

    from apps.financeiro.aliquotas import listing
    from apps.previdencia.models import CorrectionFactor

    from .planilha import reform_date, rpps_start

    secs = []
    missing = [INSTITUTION_FIELDS[f] for f in REQUIRED_FIELDS if not str(getattr(inst, f, "") or "").strip()]
    secs.append({"chave": "dados", "titulo": "Dados do RPPS", "ok": not missing, "obrigatorio": True,
                 "falta": missing, "valores": {f: getattr(inst, f, "") or "" for f in INSTITUTION_FIELDS}})

    servidor = next(g for g in listing(inst) if g["tipo"] == "SERVIDOR")
    vig = servidor["vigencias"]
    first = min((v["inicio"] for v in vig), default=None)
    avisos = []
    if first and first > date(1994, 7, 1):
        avisos.append(f"A primeira alíquota começa em {first:%m/%Y}: salários anteriores lidos pelo DESCONTO não serão "
                      "convertidos em base (o FATIMA pede desde 07/1994). Cadastre as alíquotas antigas.")
    secs.append({"chave": "aliquotas", "titulo": "Alíquotas do servidor", "ok": bool(vig), "obrigatorio": True,
                 "falta": [] if vig else ["Nenhuma alíquota cadastrada"], "avisos": avisos,
                 "valores": {"vigencias": len(vig), "primeira": first}})

    inicio, reforma = rpps_start(inst), reform_date(inst)
    reforma_decidida = _exists(inst, "previdencia.vigencia_reforma_local")
    falta = ([] if inicio else ["Data de início do RPPS"]) + ([] if reforma_decidida else ["Reforma local (data ou “sem reforma”)"])
    secs.append({"chave": "datas", "titulo": "Datas do regime", "ok": not falta, "obrigatorio": True, "falta": falta,
                 "valores": {"inicio_rpps": inicio, "reforma": reforma, "sem_reforma": reforma_decidida and reforma is None,
                             "marco_concurso": _to_date(_param(inst, "del260.marco_concurso", None)),
                             "marco_concurso_usado": marco_concurso(inst)}})

    secs.append({"chave": "legislacao", "titulo": "Legislação local", "ok": bool(legislacao_local(inst).strip()),
                 "obrigatorio": False, "falta": [], "valores": {"legislacao_local": legislacao_local(inst)}})

    secs.append({"chave": "ficha", "titulo": "Rubricas da ficha financeira", "ok": True, "obrigatorio": False, "falta": [],
                 "valores": {k: str(_param(inst, TEXT_KEYS[k][0], "") or "") for k in ("termos_base", "termos_desconto")},
                 "padrao": {"base": "linhas com “base” + previdência/contribuição/RPPS",
                            "desconto": "Desconto Previdência, Contribuição RPPS/Previdenciária, Prev. Municipal, Fundo de Previdência"}})

    secs.append({"chave": "natureza", "titulo": "Natureza do tempo no FATIMA", "ok": True, "obrigatorio": False, "falta": [],
                 "valores": {"natureza_inss_origem": natureza(inst, "inss"), "natureza_rpps_origem": natureza(inst, "rpps")}})

    tables = list(CorrectionFactor.objects.filter(institution=inst).values("table_month").annotate(n=Count("id"))
                  .order_by("-table_month")[:6])
    secs.append({"chave": "fatores", "titulo": "Fatores de correção", "ok": bool(tables), "obrigatorio": False,
                 "falta": [], "avisos": [] if tables else ["Sem tabela de fatores, a média sai com valores nominais (sem correção)."],
                 "valores": {"tabelas": [{"mes": t["table_month"].strftime("%m/%Y"), "competencias": t["n"]} for t in tables]}})

    federal = _exists(inst, "rgps.teto") and _exists(inst, "salario_minimo")
    secs.append({"chave": "federais", "titulo": "Teto do RGPS e salário mínimo", "ok": federal, "obrigatorio": True,
                 "falta": [] if federal else ["Séries do teto do RGPS e do salário mínimo"], "valores": {}})

    from .digitacao import FORMAS, forma_trabalho

    forma = forma_trabalho(inst)
    secs.append({"chave": "forma", "titulo": "Forma de trabalho", "ok": True, "obrigatorio": False, "falta": [],
                 "valores": {"forma": forma, "descricao": FORMAS[forma]}})

    required = [s for s in secs if s["obrigatorio"]]
    return {"instituicao": inst.short_name, "secoes": secs, "pronto": all(s["ok"] for s in required),
            "prontas": sum(1 for s in required if s["ok"]), "obrigatorias": len(required)}


# ------------------------------------------------------------------ gravação
def _set_static(inst, key: str, value: str, description: str, reason: str):
    """Parâmetro sem vigência própria: nova versão a partir de hoje; no mesmo dia, atualiza a versão do dia."""
    from apps.institutions.models import Parameter
    from apps.institutions.services import set_parameter

    today = timezone.localdate()
    current = Parameter.objects.select_for_update().filter(institution=inst, key=key, valid_from__gte=today).order_by("-valid_from").first()
    if current is not None:
        if current.valid_from > today:
            raise BusinessRuleError(f"Há uma versão futura de {key}; ajuste em Parâmetros.")
        old = current.value
        current.value = value
        current.change_reason = reason or current.change_reason
        current.save(update_fields=["value", "change_reason", "updated_at"])
        log_event("UPDATE", module=MODULE, obj=current, object_repr=f"{key}: {str(old)[:60]} → {str(value)[:60]}")
        return current
    p = set_parameter(inst, key, value, today, description=description, change_reason=reason or "Configuração do RPPS")
    log_event("CREATE", module=MODULE, obj=p, object_repr=f"{key} = {str(value)[:80]}")
    return p


def _to_date(v) -> date | None:
    if not v:
        return None
    try:
        return date.fromisoformat(str(v)[:10])
    except ValueError:
        raise BusinessRuleError("Data inválida (use AAAA-MM-DD).")


@transaction.atomic
def save(inst, section: str, data: dict, user=None) -> dict:
    reason = str(data.get("motivo") or "").strip() or "Configuração do RPPS (Deliberação 260)"
    if section == "dados":
        from apps.institutions.models import Institution

        inst = Institution.objects.select_for_update().get(pk=inst.pk)
        before, changed = {}, []
        for f in INSTITUTION_FIELDS:
            if f not in data:
                continue
            v = str(data.get(f) or "").strip()
            if f in ("cnpj",):
                v = "".join(ch for ch in v if ch.isdigit())
                if v and len(v) != 14:
                    raise BusinessRuleError("CNPJ deve ter 14 dígitos.")
            if f == "uf":
                v = v.upper()[:2]
            if f == "sigfis_code":
                v = "".join(ch for ch in v if ch.isdigit())
                if v and len(v) > 4:
                    raise BusinessRuleError("O código SIGFIS (unidade gestora) tem até 4 dígitos.")
            if f in REQUIRED_FIELDS and not v:
                raise BusinessRuleError(f"Informe: {INSTITUTION_FIELDS[f]}.")
            if v != (getattr(inst, f) or ""):
                before[f] = getattr(inst, f)
                setattr(inst, f, v)
                changed.append(f)
        if changed:
            if "short_name" in changed and Institution.objects.exclude(pk=inst.pk).filter(short_name__iexact=inst.short_name).exists():
                raise BusinessRuleError("Já existe outro RPPS com esta sigla.")
            inst.full_clean(exclude=[f.name for f in inst._meta.fields if f.name not in changed])
            inst.save(update_fields=changed + ["updated_at"])
            log_event("UPDATE", module=MODULE, obj=inst, object_repr=f"Dados do RPPS: {', '.join(INSTITUTION_FIELDS[c] for c in changed)}",
                      )
    elif section == "datas":
        inicio = _to_date(data.get("inicio_rpps"))
        if not inicio:
            raise BusinessRuleError("Informe a data de início do RPPS (lei de criação do regime próprio).")
        if str(_param(inst, "previdencia.inicio_rpps", "") or "") != inicio.isoformat():
            _set_static(inst, "previdencia.inicio_rpps", inicio.isoformat(),
                        "Início do RPPS do ente (antes: tempo no órgão como INSS órgão de origem)", reason)
        if "marco_concurso" in data:  # vazio = usa o início do RPPS
            marco = _to_date(data.get("marco_concurso"))
            value = marco.isoformat() if marco else ""
            if str(_param(inst, "del260.marco_concurso", "") or "") != value and (marco or _exists(inst, "del260.marco_concurso")):
                _set_static(inst, "del260.marco_concurso", value,
                            "Data do regime estatutário do ente: antes = nomeação direta (forma de admissão sugerida)", reason)
        sem = bool(data.get("sem_reforma"))
        reforma = None if sem else _to_date(data.get("reforma"))
        if not sem and not reforma:
            raise BusinessRuleError("Informe a data da reforma local ou marque “o RPPS não fez reforma”.")
        from apps.institutions.services import set_parameter

        value = reforma.isoformat() if reforma else ""
        current = str(_param(inst, "previdencia.vigencia_reforma_local", "") or "")
        if current != value or not _exists(inst, "previdencia.vigencia_reforma_local"):
            if reforma and reforma <= timezone.localdate() and not _exists(inst, "previdencia.vigencia_reforma_local"):
                # 1º cadastro: vigência na própria data da reforma (como o pacote de regras grava)
                p = set_parameter(inst, "previdencia.vigencia_reforma_local", value, reforma,
                                  description="Início da vigência local da reforma da previdência (EC 103)", change_reason=reason)
                log_event("CREATE", module=MODULE, obj=p, object_repr=f"Reforma local desde {reforma:%d/%m/%Y}")
            else:  # quem lê usa o VALOR (a data da reforma); a mudança vale a partir de hoje
                _set_static(inst, "previdencia.vigencia_reforma_local", value,
                            "Início da vigência local da reforma da previdência (EC 103)", reason)
    elif section in ("legislacao", "ficha", "natureza"):
        keys = {"legislacao": ["legislacao_local"], "ficha": ["termos_base", "termos_desconto"],
                "natureza": ["natureza_inss_origem", "natureza_rpps_origem"]}[section]
        for k in keys:
            if k not in data:
                continue
            v = str(data.get(k) or "").strip()
            if k.startswith("natureza") and not (v.isdigit() and len(v) == 2):
                raise BusinessRuleError("O código de natureza tem 2 dígitos (ex.: 02).")
            if k.startswith("termos"):
                v = "\n".join(t.strip() for t in v.splitlines() if t.strip())[:2000]
            if v != str(_param(inst, TEXT_KEYS[k][0], "") or ""):
                _set_static(inst, TEXT_KEYS[k][0], v, TEXT_KEYS[k][1], reason)
    elif section == "forma":
        from .digitacao import FORMAS, forma_trabalho

        v = str(data.get("forma") or "").upper()
        if v not in FORMAS:
            raise BusinessRuleError("Escolha a forma de trabalho: leitor e digitação, só digitação ou só leitor.")
        if v != forma_trabalho(inst):
            _set_static(inst, "del260.forma_trabalho", v, "Forma de trabalho da remessa da Deliberação 260", reason)
    elif section == "federais":
        from apps.previdencia.management.commands.seed_rules import seed_rgps_ceiling

        seed_rgps_ceiling(inst)
        log_event("CREATE", module=MODULE, obj=inst, object_repr="Séries do teto do RGPS e do salário mínimo carregadas")
    else:
        raise BusinessRuleError("Parte da configuração desconhecida.")
    inst.refresh_from_db()
    return status(inst)


# ------------------------------------------------------------------ novo RPPS (cliente)
@transaction.atomic
def create_rpps(data: dict, user=None):
    """Cadastra um RPPS novo (instituição do tipo RPPS) já com planos, grupos de folha e séries federais. Só o
    administrador geral da instalação (superusuário) cria; depois, em Administração › Usuários, os usuários dele."""
    from apps.institutions.models import BenefitPlan, Institution, PlanKind
    from apps.institutions.services import ensure_payroll_groups
    from apps.previdencia.management.commands.seed_rules import seed_rgps_ceiling

    sigla = str(data.get("short_name") or "").strip().upper()
    nome = str(data.get("name") or "").strip()
    if not sigla or not nome:
        raise BusinessRuleError("Informe a sigla e a razão social do RPPS.")
    if Institution.objects.filter(short_name__iexact=sigla).exists():
        raise BusinessRuleError("Já existe um RPPS com esta sigla.")
    inst = Institution.objects.create(
        kind="RPPS", short_name=sigla, name=nome, ente_name=str(data.get("ente_name") or "").strip(),
        city=str(data.get("city") or "").strip(), uf=str(data.get("uf") or "").strip().upper()[:2],
        sigfis_code="".join(ch for ch in str(data.get("sigfis_code") or "") if ch.isdigit())[:4])
    for code, name, kind in (("FIN", "Plano Financeiro", PlanKind.FINANCEIRO),
                             ("PREV", "Plano Previdenciário", PlanKind.PREVIDENCIARIO)):
        BenefitPlan.objects.get_or_create(institution=inst, code=code, defaults={"name": name, "kind": kind})
    ensure_payroll_groups(inst)
    seed_rgps_ceiling(inst)
    log_event("CREATE", module=MODULE, obj=inst, object_repr=f"Novo RPPS: {sigla} — {nome}")
    return inst
