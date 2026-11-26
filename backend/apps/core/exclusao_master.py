"""
EXCLUSÃO PELO MASTER (botão de lixeira nas telas de cadastro; endpoint `admin/exclusao/`).

Só o usuário MASTER exclui, confirmando com a própria senha e um motivo. O registro é achado pela tela (o mesmo
endereço da API que a tela usa) e sempre da instituição corrente. Antes de apagar, `preview` mostra tudo o que sai
junto (registros dependentes em cascata); se outro registro ainda usa este (vínculo protegido), a exclusão é recusada
e a tela lista quem usa — exclua ou corrija esses antes, ou só inative.
Nunca apaga: trilha de auditoria (imutável), usuários/perfis (Administração tem a sua tela) e a própria instituição.
Tudo fica na auditoria com os dados do registro apagado, quem, quando e o motivo.
"""
from django.db import transaction
from django.db.models.deletion import Collector, ProtectedError, RestrictedError
from django.urls import Resolver404, resolve

from apps.audit.services import log_event
from apps.core.exceptions import BusinessRuleError

BLOCKED_APPS = {"audit", "accounts", "auth", "contenttypes", "sessions", "admin"}
BLOCKED_MODELS = {"institutions.institution"}
MODULE = "admin.exclusao"


def _label(model) -> str:
    return f"{model._meta.app_label}.{model._meta.model_name}"


def resolve_target(institution, endpoint: str, pk: str):
    """Registro pela tela: `endpoint` é o endereço da API da lista (ex.: "organs")."""
    endpoint = (endpoint or "").strip().strip("/")
    if not endpoint or not pk or "?" in endpoint:
        raise BusinessRuleError("Registro não informado.")
    try:
        match = resolve(f"/api/v1/{endpoint}/{pk}/")
    except Resolver404:
        raise BusinessRuleError("Tela não encontrada para exclusão.") from None
    cls = getattr(match.func, "cls", None)
    qs = getattr(cls, "queryset", None)
    if qs is None:
        raise BusinessRuleError("Esta tela não permite a exclusão geral.")
    model = qs.model
    if model._meta.app_label in BLOCKED_APPS or _label(model) in BLOCKED_MODELS:
        raise BusinessRuleError("Este tipo de registro não pode ser excluído por aqui.")
    try:
        obj = model._default_manager.filter(pk=pk).first()
    except Exception:  # noqa: BLE001 — id malformado
        obj = None
    if obj is None:
        raise BusinessRuleError("Registro não encontrado.")
    inst_id = getattr(obj, "institution_id", None)
    if inst_id is None or inst_id != institution.pk:
        raise BusinessRuleError("O registro não é desta instituição.")
    return obj


def _collect(obj):
    col = Collector(using="default")
    try:
        col.collect([obj])
    except (ProtectedError, RestrictedError) as e:
        objs = list(getattr(e, "protected_objects", None) or getattr(e, "restricted_objects", None) or [])
        groups: dict = {}
        for o in objs:
            groups.setdefault(str(o._meta.verbose_name_plural), []).append(str(o)[:80])
        return None, [{"tipo": k, "quantidade": len(v), "exemplos": v[:5]} for k, v in groups.items()]
    for model in col.data:
        if model._meta.app_label in BLOCKED_APPS and model._meta.app_label != "accounts":
            return None, [{"tipo": str(model._meta.verbose_name_plural), "quantidade": len(col.data[model]),
                           "exemplos": ["registro que não pode ser apagado"]}]
    return col, []


def preview(obj) -> dict:
    col, blockers = _collect(obj)
    if col is None:
        return {"registro": str(obj), "tipo": str(obj._meta.verbose_name), "pode_excluir": False, "bloqueios": blockers}
    removed = []
    for model, items in col.data.items():
        removed.append({"tipo": str(model._meta.verbose_name_plural), "quantidade": len(items)})
    for qs in col.fast_deletes:
        n = qs.count()
        if n:
            removed.append({"tipo": str(qs.model._meta.verbose_name_plural), "quantidade": n})
    return {"registro": str(obj), "tipo": str(obj._meta.verbose_name), "pode_excluir": True, "removidos": removed}


def _snapshot(obj) -> dict:
    out = {}
    for f in obj._meta.concrete_fields:
        v = getattr(obj, f.attname)
        out[f.attname] = v if isinstance(v, (int, float, bool, type(None))) else str(v)[:500]
    return out


@transaction.atomic
def delete(obj, user, password: str, reason: str) -> dict:
    from apps.accounts.services import user_is_master
    from apps.concessao.workflow import confirm_password

    if not user_is_master(user, obj.institution):
        raise BusinessRuleError("Só o usuário MASTER pode excluir por aqui.")
    reason = (reason or "").strip()
    if len(reason) < 10:
        raise BusinessRuleError("Informe o motivo da exclusão (mínimo de 10 caracteres).")
    confirm_password(user, password)
    info = preview(obj)
    if not info["pode_excluir"]:
        raise BusinessRuleError("Não é possível excluir: outros registros ainda usam este ("
                                + "; ".join(f"{b['quantidade']} {b['tipo']}" for b in info["bloqueios"]) + ").")
    col, _ = _collect(obj)
    data, label, name = _snapshot(obj), _label(type(obj)), str(obj)
    log_event("DELETE", module=MODULE, object_repr=f"Excluído pelo MASTER — {info['tipo']}: {name}"[:255],
              justification=reason, extra={"modelo": label, "id": str(obj.pk), "dados": data,
                                           "removidos": info["removidos"]})
    col.delete()
    return {"excluido": name, "removidos": info["removidos"]}
