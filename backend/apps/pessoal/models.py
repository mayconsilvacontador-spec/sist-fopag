"""
Folha de ATIVOS (servidores em atividade) — separada da folha de benefícios (aposentados e pensionistas, app `folha`).

Serve a Prefeituras, Câmaras, Autarquias, Fundações e ao próprio RPPS (servidores do instituto). Uma folha por
ÓRGÃO (empregador) e competência. O vencimento vem da TABELA DE VENCIMENTOS (cargo × nível, com vigência); vantagens e
descontos vêm das RUBRICAS e dos LANÇAMENTOS de cada vínculo; a contribuição ao RPPS e o IRRF são calculados. O
contracheque guarda o que foi pago (código, nome e valor de cada rubrica) — mudar a rubrica depois não altera o passado.
"""
from django.conf import settings
from django.db import models
from django.db.models import Q

from apps.core.models import InstitutionScopedModel, ValidityModel


class SalaryScale(InstitutionScopedModel, ValidityModel):
    """Tabela de vencimentos: valor do cargo (e nível/referência) a partir de uma data. Reajuste = nova vigência."""

    position = models.ForeignKey("cadastros.Position", on_delete=models.PROTECT, related_name="+", verbose_name="cargo")
    level = models.CharField("nível / referência", max_length=50, blank=True,
                             help_text="Igual ao 'classe / nível' do vínculo. Vazio = vale para todos os níveis.")
    amount = models.DecimalField("vencimento", max_digits=15, decimal_places=2)
    legal_basis = models.CharField("lei / ato", max_length=200, blank=True)

    class Meta:
        db_table = "salary_scales"
        ordering = ["position__name", "level", "-valid_from"]
        constraints = [
            models.UniqueConstraint(fields=["institution", "position", "level", "valid_from"], name="uq_salary_scale"),
            models.CheckConstraint(condition=Q(amount__gt=0), name="ck_salary_scale_amount"),
        ]


class RubricKind(models.TextChoices):
    PROVENTO = "PROVENTO", "Provento (vantagem)"
    DESCONTO = "DESCONTO", "Desconto"


class RubricCalc(models.TextChoices):
    VENCIMENTO = "VENCIMENTO", "Vencimento (tabela de vencimentos)"
    ADICIONAL_TEMPO = "ADICIONAL_TEMPO", "Adicional por tempo de serviço (% do vencimento)"
    LANCAMENTO = "LANCAMENTO", "Lançamento (valor fixo ou % do vencimento)"
    FALTAS = "FALTAS", "Faltas (desconto pelos dias do histórico funcional)"
    CONTRIB_RPPS = "CONTRIB_RPPS", "Contribuição ao RPPS (calculada)"
    CONTRIB_INSS = "CONTRIB_INSS", "Contribuição ao INSS — comissionados (calculada)"
    IRRF = "IRRF", "IRRF (calculado)"
    DECIMO_TERCEIRO = "DECIMO_TERCEIRO", "13º salário — gratificação natalina (calculado)"
    ADIANTAMENTO_13 = "ADIANTAMENTO_13", "Desconto do adiantamento do 13º já pago (calculado)"
    CONTRIB_13 = "CONTRIB_13", "Contribuição previdenciária sobre o 13º (calculada)"
    IRRF_13 = "IRRF_13", "IRRF sobre o 13º — tributação exclusiva (calculado)"
    TERCO_FERIAS = "TERCO_FERIAS", "1/3 de férias (calculado pelas férias do histórico funcional)"
    FERIAS_INDENIZADAS = "FERIAS_INDENIZADAS", "Férias não gozadas + 1/3 — indenização na rescisão (calculado)"


class PercentBase(models.TextChoices):
    VENCIMENTO = "VENCIMENTO", "Vencimento (proporcional aos dias)"
    BASE_RPPS = "BASE_RPPS", "Base de contribuição ao RPPS"
    PROVENTOS = "PROVENTOS", "Total de proventos"


class Rounding(models.TextChoices):
    ARREDONDAR = "ARREDONDAR", "Arredondar (0,005 sobe)"
    TRUNCAR = "TRUNCAR", "Truncar (despreza a partir da 3ª casa)"


AUTOMATIC = {RubricCalc.VENCIMENTO, RubricCalc.ADICIONAL_TEMPO, RubricCalc.FALTAS, RubricCalc.CONTRIB_RPPS,
             RubricCalc.CONTRIB_INSS, RubricCalc.IRRF, RubricCalc.DECIMO_TERCEIRO, RubricCalc.ADIANTAMENTO_13,
             RubricCalc.CONTRIB_13, RubricCalc.IRRF_13, RubricCalc.TERCO_FERIAS, RubricCalc.FERIAS_INDENIZADAS}


class ActiveRubric(InstitutionScopedModel):
    code = models.CharField("código", max_length=10)
    name = models.CharField("nome", max_length=120)
    kind = models.CharField("tipo", max_length=10, choices=RubricKind.choices)
    calc = models.CharField("forma de cálculo", max_length=20, choices=RubricCalc.choices, default=RubricCalc.LANCAMENTO)
    inc_rpps = models.BooleanField("incide contribuição ao RPPS", default=True)
    inc_ir = models.BooleanField("incide IRRF", default=True)
    inc_13 = models.BooleanField("entra na base do 13º e das férias", default=False,
                                 help_text="Vantagens permanentes (vencimento, adicionais, gratificações incorporadas).")
    # adicional por tempo: percentual a cada N anos, com limite
    percent = models.DecimalField("percentual por período", max_digits=6, decimal_places=2, null=True, blank=True)
    period_years = models.PositiveSmallIntegerField("a cada (anos)", null=True, blank=True)
    max_percent = models.DecimalField("limite (%)", max_digits=6, decimal_places=2, null=True, blank=True)
    legal_basis = models.CharField("fundamentação", max_length=200, blank=True)
    # regras para reproduzir o sistema de origem (migração): base do percentual, proporcionalidade e centavos
    percent_base = models.CharField("percentual calculado sobre", max_length=12, choices=PercentBase.choices,
                                    default=PercentBase.VENCIMENTO)
    prorate = models.BooleanField("valor fixo proporcional aos dias trabalhados", default=False)
    rounding = models.CharField("centavos", max_length=10, choices=Rounding.choices, default=Rounding.ARREDONDAR)
    active = models.BooleanField("ativa", default=True)

    class Meta:
        db_table = "active_rubrics"
        ordering = ["code"]
        constraints = [models.UniqueConstraint(fields=["institution", "code"], name="uq_active_rubric_code")]

    def __str__(self):
        return f"{self.code} — {self.name}"


class ActiveEntry(InstitutionScopedModel):
    """Lançamento de um vínculo: gratificação, função, hora extra, consignação, desconto diverso..."""

    link = models.ForeignKey("employment.EmploymentLink", on_delete=models.PROTECT, related_name="active_entries",
                             verbose_name="vínculo")
    rubric = models.ForeignKey(ActiveRubric, on_delete=models.PROTECT, related_name="entries", verbose_name="rubrica")
    amount = models.DecimalField("valor", max_digits=15, decimal_places=2, null=True, blank=True)
    percent = models.DecimalField("% do vencimento", max_digits=7, decimal_places=3, null=True, blank=True)
    start = models.DateField("a partir da competência")
    end = models.DateField("até a competência", null=True, blank=True)
    installments = models.PositiveSmallIntegerField("parcelas", null=True, blank=True)
    paid_installments = models.PositiveSmallIntegerField("parcelas pagas", default=0)
    reference = models.CharField("referência / contrato", max_length=60, blank=True)
    process = models.ForeignKey("protocolo.Process", on_delete=models.PROTECT, null=True, blank=True, related_name="+",
                                verbose_name="processo do Protocolo (ato que autoriza)")
    notes = models.TextField("observações", blank=True)
    active = models.BooleanField("ativo", default=True)
    supplement_run = models.ForeignKey("pessoal.ActiveRun", on_delete=models.CASCADE, null=True, blank=True,
                                       related_name="supplement_entries",
                                       verbose_name="folha suplementar (só entra nela, nunca na mensal)")
    reference_competence = models.DateField("competência de referência (suplementar)", null=True, blank=True)

    class Meta:
        db_table = "active_entries"
        ordering = ["link__person__name", "rubric__code"]


class RunStatus(models.TextChoices):
    ABERTA = "ABERTA", "Aberta"
    CALCULADA = "CALCULADA", "Calculada"
    CONFERIDA = "CONFERIDA", "Conferida"
    FECHADA = "FECHADA", "Fechada"
    PAGA = "PAGA", "Paga"


EDITABLE = {RunStatus.ABERTA, RunStatus.CALCULADA, RunStatus.CONFERIDA}


class RunKind(models.TextChoices):
    MENSAL = "MENSAL", "Mensal"
    ADIANTAMENTO_13 = "ADIANTAMENTO_13", "Adiantamento do 13º"
    DECIMO = "DECIMO", "13º salário"
    SUPLEMENTAR = "SUPLEMENTAR", "Suplementar"


class ActiveRun(InstitutionScopedModel):
    """Folha mensal de um órgão (empregador)."""

    organ = models.ForeignKey("cadastros.Organ", on_delete=models.PROTECT, related_name="+", verbose_name="órgão")
    year = models.PositiveSmallIntegerField("ano")
    month = models.PositiveSmallIntegerField("mês")
    kind = models.CharField("tipo de folha", max_length=16, choices=RunKind.choices, default=RunKind.MENSAL)
    percent = models.DecimalField("% do adiantamento", max_digits=5, decimal_places=2, null=True, blank=True)
    sequence = models.PositiveSmallIntegerField("sequência", default=1)
    main_run = models.ForeignKey("self", on_delete=models.PROTECT, null=True, blank=True, related_name="supplements",
                                 verbose_name="folha principal (da suplementar)")
    supplement = models.JSONField("dados da suplementar", default=dict, blank=True)
    status = models.CharField("situação", max_length=10, choices=RunStatus.choices, default=RunStatus.ABERTA)
    totals = models.JSONField("totais", default=dict, blank=True)
    warnings = models.JSONField("avisos", default=list, blank=True)
    calculated_at = models.DateTimeField("calculada em", null=True, blank=True)
    checked_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, blank=True,
                                   related_name="+")
    checked_at = models.DateTimeField(null=True, blank=True)
    closed_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, blank=True,
                                  related_name="+")
    closed_at = models.DateTimeField(null=True, blank=True)
    close_effects = models.JSONField(default=dict, blank=True)
    payment_date = models.DateField("paga em", null=True, blank=True)

    class Meta:
        db_table = "active_runs"
        ordering = ["-year", "-month", "organ__name"]
        constraints = [models.UniqueConstraint(fields=["institution", "organ", "year", "month", "kind", "sequence"],
                                               name="uq_active_run_kind_seq")]

    def __str__(self):
        kind = "" if self.kind == RunKind.MENSAL else f" ({self.get_kind_display()})"
        return f"Folha de ativos {self.month:02d}/{self.year}{kind} — {self.organ}"


class ActivePayslip(InstitutionScopedModel):
    run = models.ForeignKey(ActiveRun, on_delete=models.CASCADE, related_name="payslips")
    link = models.ForeignKey("employment.EmploymentLink", on_delete=models.PROTECT, related_name="+")
    person = models.ForeignKey("people.Person", on_delete=models.PROTECT, related_name="+")
    registration = models.CharField("matrícula", max_length=20)
    position_name = models.CharField("cargo", max_length=150)
    segment = models.CharField("massa (fundo)", max_length=20)
    days = models.PositiveSmallIntegerField("dias trabalhados", default=30)
    gross = models.DecimalField("proventos", max_digits=15, decimal_places=2, default=0)
    discounts = models.DecimalField("descontos", max_digits=15, decimal_places=2, default=0)
    net = models.DecimalField("líquido", max_digits=15, decimal_places=2, default=0)
    rpps_base = models.DecimalField("base de contribuição", max_digits=15, decimal_places=2, default=0)
    employer_contribution = models.DecimalField("contribuição patronal", max_digits=15, decimal_places=2, default=0)
    ir_base = models.DecimalField("base do IRRF", max_digits=15, decimal_places=2, default=0)
    bank = models.JSONField("conta de crédito", default=dict, blank=True)
    memory = models.JSONField("memória de cálculo", default=dict, blank=True)
    warnings = models.JSONField("avisos", default=list, blank=True)

    class Meta:
        db_table = "active_payslips"
        ordering = ["person__name"]


class ActivePayslipItem(InstitutionScopedModel):
    payslip = models.ForeignKey(ActivePayslip, on_delete=models.CASCADE, related_name="items")
    rubric = models.ForeignKey(ActiveRubric, on_delete=models.PROTECT, null=True, related_name="+")
    source_entry = models.ForeignKey(ActiveEntry, on_delete=models.PROTECT, null=True, blank=True, related_name="+")
    code = models.CharField("código", max_length=10)
    name = models.CharField("descrição", max_length=120)
    kind = models.CharField("tipo", max_length=10, choices=RubricKind.choices)
    reference = models.CharField("referência", max_length=30, blank=True)
    amount = models.DecimalField("valor", max_digits=15, decimal_places=2)

    class Meta:
        db_table = "active_payslip_items"
        ordering = ["kind", "code"]


# ============================================================ ficha financeira (histórico importado)
class FinancialCategory(models.TextChoices):
    """Papel da rubrica no controle da contribuição (o código/nome variam de sistema para sistema)."""

    NENHUMA = "", "Outras"
    CONTRIB_RPPS = "CONTRIB_RPPS", "Contribuição do servidor ao RPPS (desconto)"
    BASE_RPPS = "BASE_RPPS", "Base de contribuição ao RPPS (informativa)"
    INCIDE_RPPS = "INCIDE_RPPS", "Provento que entra na base do RPPS"
    PATRONAL = "PATRONAL", "Contribuição patronal (informativa)"
    IRRF = "IRRF", "Imposto de renda (desconto)"


class FinancialImport(InstitutionScopedModel):
    """Arquivo de ficha financeira importado (sistema anterior da Prefeitura/órgão)."""

    file_name = models.CharField("arquivo", max_length=255)
    sha256 = models.CharField("hash do arquivo", max_length=64)
    person = models.ForeignKey("people.Person", on_delete=models.PROTECT, null=True, blank=True, related_name="+",
                               verbose_name="servidor (importação individual)")
    summary = models.JSONField("resumo", default=dict, blank=True)

    class Meta:
        db_table = "financial_imports"
        ordering = ["-created_at"]


class FinancialLine(InstitutionScopedModel):
    """
    Linha da ficha financeira IMPORTADA: uma rubrica de um vínculo numa competência. A ficha gerada pelo SIST junta
    estas linhas com os contracheques da Folha de Ativos (que não são copiados para cá).
    """

    person = models.ForeignKey("people.Person", on_delete=models.PROTECT, related_name="financial_lines")
    link = models.ForeignKey("employment.EmploymentLink", on_delete=models.PROTECT, null=True, blank=True,
                             related_name="financial_lines")
    registration = models.CharField("matrícula", max_length=20, blank=True)
    competence = models.DateField("competência (1º dia do mês)")
    payroll_kind = models.CharField("folha", max_length=12, default="MENSAL",
                                    choices=[("MENSAL", "Mensal"), ("DECIMO", "13º salário"), ("FERIAS", "Férias"),
                                             ("RESCISAO", "Rescisão"), ("COMPLEMENTAR", "Complementar")])
    code = models.CharField("código da rubrica", max_length=20)
    name = models.CharField("rubrica", max_length=120)
    nature = models.CharField("natureza", max_length=10,
                              choices=[("PROVENTO", "Provento"), ("DESCONTO", "Desconto"), ("BASE", "Base / informativa")])
    category = models.CharField("classificação", max_length=14, choices=FinancialCategory.choices, blank=True)
    amount = models.DecimalField("valor", max_digits=15, decimal_places=2)
    batch = models.ForeignKey(FinancialImport, on_delete=models.PROTECT, related_name="lines")

    class Meta:
        db_table = "financial_lines"
        ordering = ["competence", "nature", "code"]
        indexes = [models.Index(fields=["person", "competence"])]
        constraints = [models.UniqueConstraint(fields=["person", "registration", "competence", "payroll_kind", "code"],
                                               name="uniq_financial_line")]
