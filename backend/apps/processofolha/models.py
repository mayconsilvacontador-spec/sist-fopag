"""
Processo administrativo da folha: liga um processo do Protocolo a UMA folha calculada pelo motor do sistema (benefícios ou
ativos) e guarda só o que a folha não tem: versões do cálculo, atestos e os registros externos (empenho, liquidação,
pagamento, recolhimentos). Nada aqui calcula valor nem substitui a contabilidade.
"""
from django.db import models
from django.db.models import Q

from apps.core.models import InstitutionScopedModel


class Category(models.TextChoices):
    ATIVOS = "ATIVOS", "Servidores ativos"
    BENEFICIOS = "BENEFICIOS", "Aposentados e pensionistas"


class Modality(models.TextChoices):
    MENSAL = "MENSAL", "Folha mensal normal"
    SUPLEMENTAR = "SUPLEMENTAR", "Folha suplementar"
    DIFERENCAS = "DIFERENCAS", "Folha de diferenças retroativas"
    DECIMO = "DECIMO", "13º salário"
    ADIANTAMENTO_13 = "ADIANTAMENTO_13", "Adiantamento de 13º salário"


class PayrollProcess(InstitutionScopedModel):
    process = models.OneToOneField("protocolo.Process", on_delete=models.PROTECT, related_name="payroll_process",
                                   verbose_name="processo do Protocolo")
    category = models.CharField("categoria", max_length=12, choices=Category.choices)
    modality = models.CharField("modalidade", max_length=16, choices=Modality.choices)
    year = models.PositiveSmallIntegerField("ano")
    month = models.PositiveSmallIntegerField("mês")
    payroll_group = models.ForeignKey("institutions.PayrollGroup", on_delete=models.PROTECT, null=True, blank=True,
                                      related_name="+", verbose_name="massa")
    organ = models.ForeignKey("cadastros.Organ", on_delete=models.PROTECT, null=True, blank=True, related_name="+",
                              verbose_name="órgão")
    fund_source = models.CharField("fundo / fonte", max_length=120, blank=True)
    payroll_run = models.ForeignKey("folha.PayrollRun", on_delete=models.SET_NULL, null=True, blank=True,
                                    related_name="processes", verbose_name="folha de benefícios")
    active_run = models.ForeignKey("pessoal.ActiveRun", on_delete=models.SET_NULL, null=True, blank=True,
                                   related_name="processes", verbose_name="folha de ativos")
    parent = models.ForeignKey("self", on_delete=models.PROTECT, null=True, blank=True, related_name="supplements",
                               verbose_name="processo da folha principal")
    checklist = models.JSONField("checklist da conferência", default=dict, blank=True)
    conference_started_at = models.DateTimeField("conferência iniciada em", null=True, blank=True)
    approved_by = models.ForeignKey("accounts.User", on_delete=models.PROTECT, null=True, blank=True, related_name="+")
    approved_at = models.DateTimeField("aprovada em", null=True, blank=True)
    approved_hash = models.CharField("hash dos valores aprovados", max_length=64, blank=True)
    concluded_by = models.ForeignKey("accounts.User", on_delete=models.PROTECT, null=True, blank=True, related_name="+")
    concluded_at = models.DateTimeField("concluído em", null=True, blank=True)

    class Meta:
        db_table = "payroll_processes"
        verbose_name = "processo de folha"
        ordering = ["-year", "-month", "-created_at"]
        constraints = [
            models.UniqueConstraint(fields=["payroll_run"], condition=Q(payroll_run__isnull=False), name="uq_process_payroll_run"),
            models.UniqueConstraint(fields=["active_run"], condition=Q(active_run__isnull=False), name="uq_process_active_run"),
        ]

    def __str__(self):
        return f"Processo {self.process.code} — {self.get_modality_display()} {self.month:02d}/{self.year}"

    @property
    def run(self):
        return self.active_run if self.active_run_id else self.payroll_run


class CalcVersion(InstitutionScopedModel):
    """Fotografia de cada cálculo de cada folha (com ou sem processo): o histórico não se perde ao recalcular."""

    payroll_run = models.ForeignKey("folha.PayrollRun", on_delete=models.SET_NULL, null=True, blank=True, related_name="versions")
    active_run = models.ForeignKey("pessoal.ActiveRun", on_delete=models.SET_NULL, null=True, blank=True, related_name="versions")
    run_label = models.CharField("folha", max_length=200)
    number = models.PositiveIntegerField("versão")
    values_hash = models.CharField("hash SHA-256 dos valores", max_length=64)
    totals = models.JSONField("totais", default=dict)
    slips = models.JSONField("contracheques (resumo)", default=list)

    class Meta:
        db_table = "payroll_calc_versions"
        verbose_name = "versão do cálculo"
        ordering = ["-created_at"]


class AttestKind(models.TextChoices):
    CONFERENCIA = "CONFERENCIA", "Conferência"
    APROVACAO = "APROVACAO", "Aprovação"
    FECHAMENTO = "FECHAMENTO", "Fechamento para pagamento"


class Attestation(InstitutionScopedModel):
    """Atesto ligado à versão do cálculo. Recalcular invalida (nunca apaga): continua no histórico, com o motivo."""

    process = models.ForeignKey(PayrollProcess, on_delete=models.CASCADE, related_name="attestations")
    kind = models.CharField("tipo", max_length=12, choices=AttestKind.choices)
    version_number = models.PositiveIntegerField("versão do cálculo", default=0)
    values_hash = models.CharField("hash dos valores", max_length=64, blank=True)
    note = models.TextField("observação", blank=True)
    invalidated_at = models.DateTimeField("invalidado em", null=True, blank=True)
    invalidated_reason = models.CharField("motivo da invalidação", max_length=255, blank=True)

    class Meta:
        db_table = "payroll_process_attestations"
        verbose_name = "atesto"
        ordering = ["created_at"]


class RecordKind(models.TextChoices):
    INCONSISTENCIA = "INCONSISTENCIA", "Inconsistência apontada"
    PARECER = "PARECER", "Parecer"
    EMPENHO = "EMPENHO", "Empenho"
    LIQUIDACAO = "LIQUIDACAO", "Liquidação"
    AUTORIZACAO = "AUTORIZACAO", "Autorização de pagamento"
    ORDEM_PAGAMENTO = "ORDEM_PAGAMENTO", "Ordem de pagamento"
    COMPROVANTE_PAGAMENTO = "COMPROVANTE_PAGAMENTO", "Comprovante de pagamento"
    RECOLHIMENTO_PREVIDENCIA = "RECOLHIMENTO_PREVIDENCIA", "Recolhimento previdenciário"
    RECOLHIMENTO_IRRF = "RECOLHIMENTO_IRRF", "Recolhimento do IRRF"
    REPASSE_CONSIGNACAO = "REPASSE_CONSIGNACAO", "Repasse de consignações"
    OUTRO = "OUTRO", "Outro documento"


class ProcessRecord(InstitutionScopedModel):
    """Registro de ato feito FORA do sistema (ex.: empenho no sistema contábil) ou apontamento da conferência, com o
    documento. Cancelar = inativar com motivo; nada é apagado."""

    process = models.ForeignKey(PayrollProcess, on_delete=models.CASCADE, related_name="records")
    kind = models.CharField("tipo", max_length=26, choices=RecordKind.choices)
    number = models.CharField("número", max_length=60, blank=True)
    date = models.DateField("data", null=True, blank=True)
    amount = models.DecimalField("valor", max_digits=15, decimal_places=2, null=True, blank=True)
    fund_source = models.CharField("fundo / fonte", max_length=120, blank=True)
    description = models.TextField("descrição", blank=True)
    attachment = models.ForeignKey("protocolo.Attachment", on_delete=models.PROTECT, null=True, blank=True, related_name="+")
    resolved_at = models.DateTimeField("resolvida em", null=True, blank=True)
    active = models.BooleanField("ativo", default=True)
    cancel_reason = models.TextField("motivo do cancelamento", blank=True)

    class Meta:
        db_table = "payroll_process_records"
        verbose_name = "registro do processo"
        ordering = ["created_at"]
