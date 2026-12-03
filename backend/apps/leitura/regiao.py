"""Seleção feita pela PESSOA na página (pedido do usuário): ela arrasta um retângulo sobre a imagem da página, o sistema
lê só o que está dentro (texto do PDF digital ou OCR do recorte em alta resolução), sugere o valor pelo tipo do item e,
depois de conferido, grava com a origem (arquivo, página, caixa) — marcado como "selecionado na página"."""
import os
import re
import subprocess
import tempfile

from django.db import transaction
from django.utils import timezone

from apps.audit.services import log_event
from apps.core.exceptions import BusinessRuleError

from .models import ReadingJob

REGION_DPI = 400


def _open_page(rf, page: int):
    """(página do PyMuPDF já na posição em que é mostrada, se foi endireitada na leitura)."""
    import pymupdf

    with rf.file.open("rb") as fh:
        doc = pymupdf.open(stream=fh.read(), filetype="pdf")
    n = int(page) - 1
    if not 0 <= n < doc.page_count:
        raise BusinessRuleError("Página inexistente.")
    pg = doc[n]
    info = next((p for p in (rf.pages or []) if p.get("n") == n + 1), None)
    turned = bool(info and info.get("rotacao") is not None)
    if turned:
        pg.set_rotation(info["rotacao"])
    return doc, pg, turned, info


def _rects(pg, turned: bool, frac):
    """Frações (0–1) da imagem mostrada → (retângulo na página sem giro, para ler/recortar; caixa no padrão das linhas
    guardadas, a mesma usada para marcar a página)."""
    import pymupdf

    try:
        fx0, fy0, fx1, fy1 = (min(1.0, max(0.0, float(v))) for v in frac)
    except (TypeError, ValueError):
        raise BusinessRuleError("Seleção inválida.") from None
    W, H = pg.rect.width, pg.rect.height  # tamanho da página como é mostrada (já girada)
    shown = pymupdf.Rect(min(fx0, fx1) * W, min(fy0, fy1) * H, max(fx0, fx1) * W, max(fy0, fy1) * H)
    if shown.width < 3 or shown.height < 3:
        raise BusinessRuleError("Selecione uma área maior (arraste o mouse sobre o dado).")
    unrot = (shown * pg.derotation_matrix).normalize()
    box = shown if turned else unrot  # página endireitada na leitura: caixas na posição em pé
    return unrot, [round(v, 2) for v in box]


def _ocr(pg, clip) -> str:
    """OCR só do recorte, em 400 dpi: tons de cinza e preto e branco (limiar de Otsu); fica a leitura com mais letras."""
    import pymupdf

    from .ocr import _otsu

    pix = pg.get_pixmap(dpi=REGION_DPI, clip=clip, colorspace=pymupdf.csGRAY)
    thr = _otsu(pix.samples)
    bw = pymupdf.Pixmap(pymupdf.csGRAY, pix.width, pix.height, pix.samples.translate(bytes(0 if v < thr else 255 for v in range(256))), False)
    best = ""
    with tempfile.TemporaryDirectory(prefix="reg-") as tmp:
        for i, img in enumerate((pix, bw)):
            img.save(f"{tmp}/{i}.png")
            for psm in ("6", "7"):  # bloco e linha única (seleção pequena)
                try:
                    out = subprocess.run(["tesseract", f"{tmp}/{i}.png", "stdout", "-l", "por", "--psm", psm],
                                         capture_output=True, text=True, timeout=60,
                                         env={**os.environ, "OMP_THREAD_LIMIT": "1"}).stdout
                except (subprocess.SubprocessError, OSError):
                    continue
                if sum(c.isalnum() for c in out) > sum(c.isalnum() for c in best):
                    best = out
    return best


def _clean(text: str) -> str:
    lines = [re.sub(r"[ \t]+", " ", ln).strip() for ln in (text or "").splitlines()]
    return "\n".join(ln for ln in lines if ln)


def guess(kind: str, text: str) -> str:
    """Valor sugerido pelo tipo do item, tirado do texto lido (a pessoa confere e corrige antes de usar)."""
    from .busca import CPF, DATE, MONEY, _iso

    one = " ".join(text.split())
    if kind == "data":
        m = DATE.search(one)
        iso = _iso(int(m.group(1)), int(m.group(2)), int(m.group(3))) if m else None
        return f"{iso[8:]}/{iso[5:7]}/{iso[:4]}" if iso else ""
    if kind == "competencia":
        m = re.search(r"\b(\d{1,2})\s*/\s*(\d{4})\b", one)
        return f"{int(m.group(1)):02d}/{m.group(2)}" if m and 1 <= int(m.group(1)) <= 12 else ""
    if kind == "dinheiro":
        vals = MONEY.findall(one)
        return vals[-1] if vals else ""
    if kind == "cpf":
        m = CPF.search(one)
        return m.group(0) if m else ""
    if kind == "sim_nao":
        up = one.upper()
        return "NAO" if re.search(r"\bN[AÃ]O\b", up) else "SIM" if re.search(r"\bSIM\b", up) else ""
    if kind == "opcao":
        return ""
    return one[:240]


def read_region(job: ReadingJob, key: str, *, file_id: str, page: int, frac) -> dict:
    from .busca import ITEMS

    rf = job.files.filter(pk=file_id).first()
    if rf is None:
        raise BusinessRuleError("Arquivo não encontrado.")
    doc, pg, turned, info = _open_page(rf, page)
    clip, box = _rects(pg, turned, frac)
    text = "" if (info or {}).get("ocr") else _clean(pg.get_text("text", clip=clip))
    via = "texto do PDF"
    if not text:
        text, via = _clean(_ocr(pg, clip)), "leitura da imagem (OCR)"
    doc.close()
    item = ITEMS.get(key or "")
    return {"texto": text, "caixa": box, "via": via, "sugestao": guess(item[3], text) if item and text else "",
            "arquivo": str(rf.pk), "pagina": int(page)}


@transaction.atomic
def use_region(job: ReadingJob, key: str, *, file_id: str, page: int, box, text: str, value: str, user=None) -> dict:
    """Grava o dado conferido pela pessoa a partir da área que ela selecionou na página."""
    from .busca import ITEMS, MONEY, _options, _require_open, _typed, checklist

    job = ReadingJob.objects.select_for_update().get(pk=job.pk)
    _require_open(job)
    item = ITEMS.get(key or "")
    if item is None or item[3] == "salarios":
        raise BusinessRuleError("Escolha um item do checklist antes de selecionar na página.")
    rf = job.files.filter(pk=file_id).first()
    if rf is None:
        raise BusinessRuleError("Arquivo não encontrado.")
    try:
        caixa = [float(v) for v in box][:4]
    except (TypeError, ValueError):
        caixa = None
    src = {"arquivo": str(rf.pk), "arquivo_nome": rf.file_name, "pagina": int(page), "linha": None,
           "caixa": caixa if caixa and len(caixa) == 4 else None, "trecho": " ".join((text or "").split())[:240],
           "selecionado": True, "em": timezone.now().isoformat(), "por": (user.get_full_name() or user.username) if user else ""}
    data = dict(job.selections or {})
    if item[3] == "linhas":
        line = " ".join((value or text or "").split())
        if len(line) < 3:
            raise BusinessRuleError("A linha está vazia: confira o texto lido.")
        data[key] = list(data.get(key) or []) + [{**src, "trecho": line[:240], "valores": [m.group(0) for m in MONEY.finditer(line)]}]
    else:
        v = _typed(item[3], value)
        if item[3] == "opcao" and v not in _options().get(key, []):
            raise BusinessRuleError("Escolha uma das opções da lista.")
        data[key] = {**src, "valor": v, "texto": str(value).strip()[:300]}
    job.selections = data
    job.save(update_fields=["selections", "updated_at"])
    log_event("UPDATE", module="concessao.leitura", obj=job,
              object_repr=f"{job} — {item[1]} selecionado na página {page} de {rf.file_name}")
    return checklist(job)
