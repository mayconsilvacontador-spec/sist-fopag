"""Seleção feita pela pessoa na página: lê só a área do retângulo e grava com a origem (dados FICTÍCIOS)."""
import pymupdf
import pytest
from django.core.files.base import ContentFile

from apps.core.exceptions import BusinessRuleError
from apps.leitura import regiao
from apps.leitura.models import ReadingFile, ReadingJob

URL = "/api/v1/leitura/leituras"


def _pdf() -> bytes:
    doc = pymupdf.open()
    pg = doc.new_page(width=600, height=800)
    pg.insert_text((100, 100), "PORTARIA N 123/2025", fontsize=14)
    pg.insert_text((100, 300), "Publicado em 03/07/2025", fontsize=12)
    pg.insert_text((100, 500), "Proventos R$ 4.174,38", fontsize=12)
    return doc.tobytes()


def _job(inst):
    job = ReadingJob.objects.create(institution=inst, title="Remessa fictícia", status="CONFERENCIA")
    rf = ReadingFile(institution=inst, job=job, file_name="ato.pdf", file_size=10, sha256="0" * 64, order=0, status="LIDO",
                     pages_total=1, pages_done=1, pages=[{"n": 1, "linhas": [], "ocr": False, "tamanho": [600, 800]}],
                     result={"documentos": [{"tipo": "ATO", "tipo_display": "Ato", "pagina_inicial": 1, "pagina_final": 1}]})
    rf.file.save("ato.pdf", ContentFile(_pdf()), save=False)
    rf.save()
    return job, rf


def test_le_so_a_area_selecionada_e_sugere_pelo_tipo(institution):
    job, rf = _job(institution)
    # retângulo em volta da linha da publicação (y ≈ 300 de 800)
    r = regiao.read_region(job, "ato.publicacao", file_id=str(rf.pk), page=1, frac=[0.1, 0.34, 0.9, 0.39])
    assert "03/07/2025" in r["texto"] and "PORTARIA" not in r["texto"] and r["via"] == "texto do PDF"
    assert r["sugestao"] == "03/07/2025"
    assert r["caixa"][:2] == [60.0, 272.0]  # 0,1 × 600 e 0,34 × 800
    r = regiao.read_region(job, "proventos.valor", file_id=str(rf.pk), page=1, frac=[0.1, 0.59, 0.9, 0.64])
    assert r["sugestao"] == "4.174,38"
    with pytest.raises(BusinessRuleError):
        regiao.read_region(job, "ato.numero", file_id=str(rf.pk), page=1, frac=[0.5, 0.5, 0.501, 0.501])


def test_grava_com_origem_pela_api(institution, master, client_for):
    job, rf = _job(institution)
    cl = client_for(master)
    r = cl.post(f"{URL}/{job.pk}/regiao/", {"item": "ato.numero", "arquivo": str(rf.pk), "pagina": 1,
                                            "fracao": [0.1, 0.09, 0.9, 0.14]}, format="json")
    assert r.status_code == 200, r.content
    lido = r.json()
    assert "123/2025" in lido["texto"]
    r = cl.post(f"{URL}/{job.pk}/regiao/usar/", {"item": "ato.numero", "arquivo": str(rf.pk), "pagina": 1, "caixa": lido["caixa"],
                                                 "texto": lido["texto"], "valor": "123/2025"}, format="json")
    assert r.status_code == 200, r.content
    job.refresh_from_db()
    d = job.selections["ato.numero"]
    assert d["valor"] == "123/2025" and d["selecionado"] is True and d["pagina"] == 1 and d["caixa"] == lido["caixa"]
    # valor conferido pelo tipo do item
    r = cl.post(f"{URL}/{job.pk}/regiao/usar/", {"item": "ato.publicacao", "arquivo": str(rf.pk), "pagina": 1, "caixa": lido["caixa"],
                                                 "texto": "x", "valor": "32/13/2025"}, format="json")
    assert r.status_code == 409  # regra de negócio: data inválida
