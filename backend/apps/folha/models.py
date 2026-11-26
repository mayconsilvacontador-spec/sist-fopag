"""
Motor da folha de benefícios (Fase 5).

- Rubrica: versionada (nova versão encerra a anterior). Cada item de folha guarda a
  VERSÃO usada, permitindo reproduzir folhas fechadas.
- Lançamento: valor fixo/variável por benefício (consignação, pensão alimentícia,
  diferenças), com competência inicial/final e parcelas.
- Folha (PayrollRun): uma por competência × folha (massa) × tipo. Etapas:
  ABERTA -> CALCULADA -> CONFERIDA -> FECHADA -> PAGA (reabertura com justificativa).
  Folha fechada não é recalculada; folha paga é imutável.
"""
from django.conf import settings
from django.db import models
from django.db.models import Q

from apps.core.models import InstitutionScopedModel


class RubricKind(models.TextChoices):
    PROVENTO = "PROVENTO", "Provento"
    DESCONTO = "DESCONTO", "Desconto"
    INFORMATIVA = "INFORMATIVA", "Informativa"


class RubricCalc(models.TextChoices):
    APOSENTADORIA = "APOSENTADORIA", "Proventos de aposentadoria (proporcional aos dias)"
    PENSAO = "PENSAO", "Pensão por morte (proporcional aos dias)"
    RETROATIVO = "RETROATIVO", "Retroativo do benefício (meses anteriores)"
    DECIMO = "DECIMO", "Gratificação natalina (13º)"
    CONTRIB_RPPS = "CONTRIB_RPPS", "Contribuição ao RPPS"
    CONTRIB_13 = "CONTRIB_13", "Contribuição ao RPPS sobre o 13º"
    IRRF = "IRRF", "IRRF"
    IRRF_13 = "IRRF_13", "IRRF sobre o 13º (tributação exclusiva)"
    IRRF_RRA = "IRRF_RRA", "IRRF sobre rendimentos acumulados (RRA)"
    PENSAO_ALIMENTICIA = "PENSAO_ALIMENTICIA", "Pensão alimentícia"
    PENSAO_ALIMENTICIA_13 = "PENSAO_ALIMENTICIA_13", "Pensão alimentícia sobre o 13º"
    CONSIGNACAO = "CONSIGNACAO", "Consignação"
    MANUAL = "MANUAL", "Lançamento (valor informado)"


# Formas de cálculo automáticas: só pode haver uma rubrica ativa de cada
AUTOMATIC_CALCS = {c for c in RubricCalc.values if c not in ("CONSIGNACAO", "MANUAL")}
# Formas que aceitam lançamentos por benefício
ENTRY_CALCS = {"CONSIGNACAO", "MANUAL", "PENSAO_ALIMENTICIA"}


class Rubric(InstitutionScopedModel):
    code = models.CharField("código", max_length=6)
    version = models.PositiveIntegerField("versão", default=1)
    name = models.CharField("descrição", max_length=80)
    kind = models.CharField("tipo", max_length=12, choices=RubricKind.choices)
    calc = models.CharField("forma de cálculo", max_length=24, choices=RubricCalc.choices)
    inc_ir = models.BooleanField("incide IRRF", default=False)
    inc_rpps = models.BooleanField("incide contribuição RPPS", default=False)
    inc_13 = models.BooleanField("integra o 13º", default=False)
    inc_margem = models.BooleanField("integra a base da margem consignável", default=False)
    ir_deduction = models.BooleanField("dedutível do IRRF (contribuição, pensão alimentícia)", default=False)
    esocial_nature = models.CharField("natureza da rubrica (eSocial, Tabela 03)", max_length=4, blank=True)
    esocial_inc_cp = models.CharField("incidência CP/RGPS (codIncCP)", max_length=2, blank=True, default="00")
    esocial_inc_irrf = models.CharField("incidência IRRF (codIncIRRF)", max_length=4, blank=True)
    esocial_inc_cprp = models.CharField("incidência RPPS (codIncCPRP)", max_length=2, blank=True)
    valid_from = models.DateField("vigência inicial")
    valid_to = models.DateField("vigência final", null=True, blank=True)
    change_reason = models.TextField("motivo da versão", blank=True)
    active = models.BooleanField("ativa", default=True)

    class Meta:
        db_table = "payroll_rubrics"
        verbose_name = "rubrica"
        ordering = ["code", "-version"]
        constraints = [models.UniqueConstraint(fields=["institution", "code", "version"], name="uq_rubric_version")]

    def __str__(self):
        return f"{self.code} - {self.name}"


class Consignee(InstitutionScopedModel):
    name = models.CharField("consignatária", max_length=150)
    cnpj = models.CharField("CNPJ", max_length=14, blank=True)
    kind = models.CharField("tipo", max_length=12, choices=[("BANCO", "Instituição financeira"),
                                                             ("SINDICATO", "Sindicato"), ("ASSOCIACAO", "Associação"),
                                                             ("OUTROS", "Outros")])
    active = models.BooleanField("ativa", default=True)

    class Meta:
        db_table = "payroll_consignees"
        verbose_name = "consignatária"
        ordering = ["name"]

    def __str__(self):
        return self.name


class Entry(InstitutionScopedModel):
    """Lançamento fixo ou por prazo em um benefício (competências no 1º dia do mês)."""

    benefit = models.ForeignKey("concessao.Benefit", on_delete=models.PROTECT, related_name="entries",
                                verbose_name="benefício")
    rubric_code = models.CharField("rubrica", max_length=6)
    description = models.CharField("descrição complementar", max_length=120, blank=True)
    amount = models.DecimalField("valor", max_digits=15, decimal_places=2, null=True, blank=True)
    percent = models.DecimalField("percentual", max_digits=7, decimal_places=3, null=True, blank=True)
    base = models.CharField("base do percentual", max_length=8, blank=True,
                            choices=[("BRUTO", "Rendimento bruto"), ("LIQUIDO", "Bruto − contribuição − IRRF")])
    start = models.DateField("competência inicial")
    end = models.DateField("competência final", null=True, blank=True)
    installments = models.PositiveSmallIntegerField("nº de parcelas", null=True, blank=True)
    paid_installments = models.PositiveSmallIntegerField("parcelas pagas", default=0)
    consignee = models.ForeignKey(Consignee, on_delete=models.PROTECT, null=True, blank=True, related_name="entries",
                                  verbose_name="consignatária")
    contract = models.CharField("contrato / processo judicial", max_length=60, blank=True)
    process = models.ForeignKey("protocolo.Process", on_delete=models.PROTECT, null=True, blank=True, related_name="+",
                                verbose_name="processo do Protocolo (ato que autoriza)")
    alimony_beneficiary = models.ForeignKey("people.Person", on_delete=models.PROTECT, null=True, blank=True,
                                            related_name="+", verbose_name="alimentando (pensão alimentícia)")
    on_13 = models.BooleanField("incide também sobre o 13º (pensão alimentícia)", default=True)
    supplement_run = models.ForeignKey("folha.PayrollRun", on_delete=models.CASCADE, null=True, blank=True,
                                       related_name="supplement_entries",
                                       verbose_name="folha suplementar (só entra nela, nunca na mensal)")
    reference_competence = models.DateField("competência de referência (suplementar)", null=True, blank=True)
    active = models.BooleanField("ativo", default=True)
    notes = models.TextField("observações", blank=True)

    class Meta:
        db_table = "payroll_entries_fixed"
        verbose_name = "lançamento"
        ordering = ["benefit", "rubric_code"]
        constraints = [
            models.CheckConstraint(condition=Q(amount__isnull=False) | Q(percent__isnull=False),
                                   name="ck_entry_amount_or_percent"),
        ]


class IrExemption(InstitutionScopedModel):
    """Isenção de IR por moléstia grave (Lei 7.713/1988, art. 6º, XIV) — exige laudo oficial."""

    person = models.ForeignKey("people.Person", on_delete=models.PROTECT, related_name="ir_exemptions",
                               verbose_name="beneficiário")
    start = models.DateField("início da isenção")
    end = models.DateField("fim da isenção (laudo com validade)", null=True, blank=True)
    disease = models.CharField("moléstia (Lei 7.713, art. 6º, XIV)", max_length=120)
    report = models.CharField("laudo pericial (órgão oficial, nº e data)", max_length=200)
    active = models.BooleanField("ativa", default=True)

    class Meta:
        db_table = "payroll_ir_exemptions"
        verbose_name = "isenção de IR"
        ordering = ["person__name", "-start"]


class RunKind(models.TextChoices):
    MENSAL = "MENSAL", "Mensal"
    DECIMO = "DECIMO", "13º (gratificação natalina)"
    SUPLEMENTAR = "SUPLEMENTAR", "Suplementar"


class RunStatus(models.TextChoices):
    ABERTA = "ABERTA", "Aberta"
    CALCULADA = "CALCULADA", "Calculada"
    CONFERIDA = "CONFERIDA", "Conferida"
    FECHADA = "FECHADA", "Fechada"
    PAGA = "PAGA", "Paga"


class PayrollRun(InstitutionScopedModel):
    competence = models.ForeignKey("institutions.Competence", on_delete=models.PROTECT, related_name="payroll_runs",
                                   verbose_name="competência")
    payroll_group = models.ForeignKey("institutions.PayrollGroup", on_delete=models.PROTECT, related_name="runs",
                                      verbose_name="folha")
    kind = models.CharField("tipo", max_length=12, choices=RunKind.choices, default=RunKind.MENSAL)
    sequence = models.PositiveSmallIntegerField("sequência", default=1)
    status = models.CharField("situação", max_length=10, choices=RunStatus.choices, default=RunStatus.ABERTA)
    totals = models.JSONField("totais", default=dict, blank=True)
    warnings = models.JSONField("avisos do cálculo", default=list, blank=True)
    calculated_at = models.DateTimeField("calculada em", null=True, blank=True)
    checked_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, blank=True,
                                   related_name="+", verbose_name="conferida por")
    checked_at = models.DateTimeField("conferida em", null=True, blank=True)
    closed_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, blank=True,
                                  related_name="+", verbose_name="fechada por")
    closed_at = models.DateTimeField("fechada em", null=True, blank=True)
    payment_date = models.DateField("data do pagamento", null=True, blank=True)
    close_effects = models.JSONField("efeitos do fechamento (para reabertura)", default=dict, blank=True)
    main_run = models.ForeignKey("self", on_delete=models.PROTECT, null=True, blank=True, related_name="supplements",
                                 verbose_name="folha principal (da suplementar)")
    supplement = models.JSONField("dados da suplementar (motivo, fundamento, competências de referência, documento)",
                                  default=dict, blank=True)

    class Meta:
        db_table = "payroll_runs"
        verbose_name = "folha"
        ordering = ["-competence__year", "-competence__month", "payroll_group__segment", "kind", "sequence"]
        constraints = [
            models.UniqueConstraint(fields=["competence", "payroll_group", "kind", "sequence"], name="uq_payroll_run"),
        ]

    def __str__(self):
        return f"Folha {self.get_kind_display()} {self.competence} — {self.payroll_group.code}"


class PayrollEntry(InstitutionScopedModel):
    """Resultado por benefício na folha (contracheque)."""

    run = models.ForeignKey(PayrollRun, on_delete=models.CASCADE, related_name="entries", verbose_name="folha")
    benefit = models.ForeignKey("concessao.Benefit", on_delete=models.PROTECT, related_name="payroll_entries",
                                verbose_name="benefício")
    beneficiary = models.ForeignKey("people.Person", on_delete=models.PROTECT, related_name="payroll_entries",
                                    verbose_name="beneficiário")
    gross = models.DecimalField("rendimentos", max_digits=15, decimal_places=2, default=0)
    discounts = models.DecimalField("descontos", max_digits=15, decimal_places=2, default=0)
    net = models.DecimalField("líquido", max_digits=15, decimal_places=2, default=0)
    ir_base = models.DecimalField("base do IRRF", max_digits=15, decimal_places=2, default=0)
    rpps_base = models.DecimalField("base da contribuição", max_digits=15, decimal_places=2, default=0)
    bank = models.JSONField("conta de crédito", default=dict, blank=True)
    memory = models.JSONField("memória de cálculo", default=dict, blank=True)
    warnings = models.JSONField("avisos", default=list, blank=True)

    class Meta:
        db_table = "payroll_results"
        verbose_name = "contracheque"
        ordering = ["beneficiary__name"]
        constraints = [models.UniqueConstraint(fields=["run", "benefit"], name="uq_payroll_result")]


class PayrollItem(InstitutionScopedModel):
    entry = models.ForeignKey(PayrollEntry, on_delete=models.CASCADE, related_name="items", verbose_name="contracheque")
    rubric = models.ForeignKey(Rubric, on_delete=models.PROTECT, related_name="+", verbose_name="rubrica (versão)")
    code = models.CharField("código", max_length=6)
    name = models.CharField("descrição", max_length=120)
    kind = models.CharField("tipo", max_length=12, choices=RubricKind.choices)
    reference = models.CharField("referência", max_length=30, blank=True)
    amount = models.DecimalField("valor", max_digits=15, decimal_places=2)
    source_entry = models.ForeignKey(Entry, on_delete=models.PROTECT, null=True, blank=True, related_name="+",
                                     verbose_name="lançamento de origem")

    class Meta:
        db_table = "payroll_items"
        verbose_name = "item da folha"
        ordering = ["kind", "code"]


class ReadjustmentTarget(models.TextChoices):
    BENEFICIOS = "BENEFICIOS", "Aposentados e pensionistas (valor do benefício)"
    ATIVOS = "ATIVOS", "Servidores ativos (tabela de vencimentos)"


class ReadjustmentStatus(models.TextChoices):
    SIMULADO = "SIMULADO", "Simulado (a aplicar)"
    APLICADO = "APLICADO", "Aplicado"
    CANCELADO = "CANCELADO", "Cancelado"


class Readjustment(InstitutionScopedModel):
    """Reajuste em massa por lei/decreto: percentual sobre um público (plano, paridade, cargo, classe/nível).
    Simulado primeiro (itens com valor anterior e novo); aplicado com senha — benefício recebe evento REAJUSTE e
    novo valor, tabela de vencimentos recebe nova vigência (os adicionais em % do vencimento acompanham)."""

    title = models.CharField("descrição", max_length=150)
    act = models.CharField("lei / decreto", max_length=150)
    effective = models.DateField("vigência (1º dia do mês)")
    target = models.CharField("público", max_length=12, choices=ReadjustmentTarget.choices)
    filters = models.JSONField("filtros", default=dict, blank=True)
    percent = models.DecimalField("percentual", max_digits=8, decimal_places=4)
    extend_parity = models.BooleanField("estender aos aposentados/pensionistas com paridade do mesmo cargo", default=False)
    process = models.ForeignKey("protocolo.Process", on_delete=models.PROTECT, null=True, blank=True, related_name="+",
                                verbose_name="processo do Protocolo (ato que autoriza)")
    status = models.CharField("situação", max_length=10, choices=ReadjustmentStatus.choices, default=ReadjustmentStatus.SIMULADO)
    totals = models.JSONField("totais", default=dict, blank=True)
    applied_at = models.DateTimeField("aplicado em", null=True, blank=True)
    applied_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, blank=True,
                                   related_name="+", verbose_name="aplicado por")

    class Meta:
        db_table = "payroll_readjustments"
        verbose_name = "reajuste em massa"
        ordering = ["-effective", "-created_at"]


class ReadjustmentItem(InstitutionScopedModel):
    readjustment = models.ForeignKey(Readjustment, on_delete=models.CASCADE, related_name="items", verbose_name="reajuste")
    benefit = models.ForeignKey("concessao.Benefit", on_delete=models.PROTECT, null=True, blank=True, related_name="+")
    scale = models.ForeignKey("pessoal.SalaryScale", on_delete=models.PROTECT, null=True, blank=True, related_name="+")
    label = models.CharField("quem / o quê", max_length=255)
    group = models.CharField("grupo", max_length=80, blank=True)
    old_amount = models.DecimalField("valor anterior", max_digits=15, decimal_places=2)
    new_amount = models.DecimalField("valor novo", max_digits=15, decimal_places=2)

    class Meta:
        db_table = "payroll_readjustment_items"
        verbose_name = "item do reajuste"
        ordering = ["group", "label"]


class DifferenceOrigin(models.TextChoices):
    REVISAO = "REVISAO", "Revisão administrativa"
    JUDICIAL = "JUDICIAL", "Decisão judicial"
    TCE = "TCE", "Determinação do TCE"
    OUTRA = "OUTRA", "Outra"


class DifferenceStatus(models.TextChoices):
    PENDENTE = "PENDENTE", "A pagar / descontar"
    PAGA = "PAGA", "Incluída em folha fechada"
    CANCELADA = "CANCELADA", "Cancelada"


class Difference(InstitutionScopedModel):
    """Diferenças de meses já pagos quando o valor do benefício muda com efeito retroativo (revisão, decisão judicial,
    TCE) — `diferencas.py`. Mês a mês: pago × devido (com a contribuição de cada mês). A folha da competência `pay_from`
    em diante inclui o total: ano corrente tributado no mês, anos anteriores como RRA; total negativo = reposição."""

    benefit = models.ForeignKey("concessao.Benefit", on_delete=models.PROTECT, related_name="differences",
                                verbose_name="benefício")
    origin = models.CharField("origem", max_length=10, choices=DifferenceOrigin.choices, default=DifferenceOrigin.REVISAO)
    process = models.ForeignKey("protocolo.Process", on_delete=models.PROTECT, null=True, blank=True, related_name="+",
                                verbose_name="processo do Protocolo")
    concession = models.ForeignKey("concessao.Concession", on_delete=models.PROTECT, null=True, blank=True,
                                   related_name="differences", verbose_name="revisão")
    reason = models.TextField("motivo / fundamento")
    start = models.DateField("desde a competência")
    end = models.DateField("até a competência")
    old_amount = models.DecimalField("valor anterior (meses sem folha no SIST)", max_digits=15, decimal_places=2,
                                     null=True, blank=True)
    new_amount = models.DecimalField("valor devido", max_digits=15, decimal_places=2)
    months = models.JSONField("memória mês a mês", default=list)
    total = models.DecimalField("total", max_digits=15, decimal_places=2)
    contribution_total = models.DecimalField("contribuição sobre as diferenças", max_digits=15, decimal_places=2, default=0)
    pay_from = models.DateField("incluir na folha a partir de")
    status = models.CharField("situação", max_length=10, choices=DifferenceStatus.choices, default=DifferenceStatus.PENDENTE)
    paid_run = models.ForeignKey("folha.PayrollRun", on_delete=models.SET_NULL, null=True, blank=True, related_name="+",
                                 verbose_name="folha em que foi incluída")
    cancel_reason = models.TextField("motivo do cancelamento", blank=True)

    class Meta:
        db_table = "payroll_differences"
        verbose_name = "diferença de benefício"
        ordering = ["-created_at"]


class LegacyPayrollLine(InstitutionScopedModel):
    """Linha do contracheque do SISTEMA ANTERIOR (folha de benefícios), importada só para a CONFERÊNCIA da folha
    paralela por beneficiário (`conferencia.py`). Não entra em cálculo, DIPR nem ficha financeira dos ativos."""

    person = models.ForeignKey("people.Person", on_delete=models.PROTECT, related_name="+", verbose_name="beneficiário")
    benefit = models.ForeignKey("concessao.Benefit", on_delete=models.PROTECT, null=True, blank=True, related_name="+",
                                verbose_name="benefício")
    registration = models.CharField("matrícula", max_length=20, blank=True)
    competence = models.DateField("competência (1º dia do mês)")
    payroll_kind = models.CharField("folha", max_length=8, default="MENSAL",
                                    choices=[("MENSAL", "Mensal"), ("DECIMO", "13º salário")])
    code = models.CharField("código da rubrica (sistema anterior)", max_length=20)
    name = models.CharField("rubrica", max_length=120)
    nature = models.CharField("natureza", max_length=8, choices=[("PROVENTO", "Provento"), ("DESCONTO", "Desconto"),
                                                                 ("BASE", "Base / informativa")])
    category = models.CharField("classificação", max_length=14, blank=True,
                                choices=[("", "Outras"), ("CONTRIB_RPPS", "Contribuição previdenciária"), ("IRRF", "IRRF")])
    amount = models.DecimalField("valor", max_digits=15, decimal_places=2)
    file_name = models.CharField("arquivo", max_length=255, blank=True)

    class Meta:
        db_table = "payroll_legacy_lines"
        verbose_name = "linha da folha do sistema anterior"
        ordering = ["competence", "person__name", "code"]
        constraints = [models.UniqueConstraint(fields=["person", "registration", "competence", "payroll_kind", "code"],
                                               name="uq_legacy_payroll_line")]
