"""Séries históricas: IRRF mensal desde 1991 e teto do RGPS desde 1991 (sem alterar vigências já cadastradas)."""
from datetime import date
from decimal import Decimal

from apps.folha.defaults import seed_payroll
from apps.folha.historico import IRRF_HISTORY
from apps.folha.tax import IrTable, compute_ir, contribution
from apps.institutions.models import Parameter
from apps.institutions.services import get_parameter
from apps.previdencia.management.commands.seed_rules import seed_rgps_ceiling


def test_tabelas_historicas(institution):
    seed_payroll(institution)
    seed_rgps_ceiling(institution)
    seed_payroll(institution)  # repetir não duplica
    assert Parameter.objects.filter(institution=institution, key="irrf.tabela").count() == len(IRRF_HISTORY) + 3

    # vigências encadeadas, sem buraco, de 01/1991 até a tabela atual
    versions = list(Parameter.objects.filter(institution=institution, key="irrf.tabela").order_by("valid_from"))
    assert versions[0].valid_from == date(1991, 1, 1)
    for a, b in zip(versions, versions[1:]):
        assert (b.valid_from - a.valid_to).days == 1, (a.valid_from, b.valid_from)

    # 2012 (Receita): base R$ 3.000,00 → 15% − 306,80 = 143,20; dependente R$ 164,56
    t = IrTable.load(institution, date(2012, 6, 1))
    assert t.tax(Decimal("3000.00"))[0] == Decimal("143.20") and t.dependent == Decimal("164.56")
    # 1997: alíquota máxima 25% (Lei 9.250/1995); 1998: 27,5%
    assert IrTable.load(institution, date(1997, 5, 1)).tax(Decimal("2000"))[1] == Decimal("0.25")
    assert IrTable.load(institution, date(1998, 5, 1)).tax(Decimal("2000"))[0] == Decimal("190.00")
    # tabela antiga sem desconto simplificado: usa as deduções legais
    r = compute_ir(IrTable.load(institution, date(2010, 3, 1)), taxable=Decimal("3000"), pension_income=Decimal("3000"),
                   contribution=Decimal("0"), dependents=1, alimony=Decimal("0"), over_65=True, molestia=False)
    assert r.method == "LEGAL" and r.exempt_65 == Decimal("1499.15")
    # toda tabela fecha a conta da progressiva (parcela a deduzir coerente, ±0,1% de arredondamento da UFIR)
    for _, tab in IRRF_HISTORY:
        f = [(Decimal(l) if l else None, Decimal(a), Decimal(d)) for l, a, d in tab["faixas"]]
        for k in range(1, len(f)):
            calc = f[k - 1][2] + f[k - 1][0] * (f[k][1] - f[k - 1][1])
            assert abs(calc - f[k][2]) <= max(Decimal("0.10"), calc * Decimal("0.001")), (_, k)

    # teto do RGPS desde 1991 (moeda da época na descrição) e contribuição do aposentado acima do teto
    assert get_parameter(institution, "rgps.teto", date(1991, 1, 1)) is not None
    p93 = Parameter.objects.get(institution=institution, key="rgps.teto", valid_from=date(1993, 8, 1))
    assert "CR$" in p93.description and p93.valid_to == date(1993, 8, 31)
    teto_2012 = Decimal(str(get_parameter(institution, "rgps.teto", date(2012, 6, 1))))
    assert teto_2012 == Decimal("3916.20")
    assert contribution(Decimal("5000.00"), teto_2012, Decimal("0.11")) == Decimal("119.22")
