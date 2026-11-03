"""Processo INTEIRO num PDF só (fictício): cada página no documento certo, dados do processo e do TCE, e
separação por tipo para a pasta do servidor."""
import pymupdf
from django.core.files.uploadedfile import SimpleUploadedFile

from apps.leitura.services import _parts_by_type, _split_pdf

from .test_leitura_inteligente import CPF, _pdf_local

URL = "/api/v1/leitura"
CPF_FMT = f"{CPF[:3]}.{CPF[3:6]}.{CPF[6:9]}-{CPF[9:]}"

PAGINAS = [
    ["INSTITUTO DE PREVIDENCIA FICTICIO", "EXERCICIO DE 2023", "Requerente SERVIDORA FICTICIA DE TESTE",
     "Assunto APOSENTADORIA", "Processo no 777/23"],
    ["EXCELENTISSIMO SENHOR PRESIDENTE DO INSTITUTO FICTICIO", "Nome: SERVIDORA FICTICIA DE TESTE", f"CPF: {CPF_FMT}",
     "vem requerer aposentadoria voluntaria por idade", "Processo no 777/23"],
    ["DECLARACAO", "Declaro que nao acumulo cargo, funcao ou emprego publico.", "Processo no 777/23"],
    ["SECRETARIA MUNICIPAL DE ADMINISTRACAO", "HISTORICO FUNCIONAL", "Nome: SERVIDORA FICTICIA DE TESTE",
     "Matricula: 4321", "Data Admissao: 01/03/2000", "Cargo: SERVENTE"],
    ["SECRETARIA MUNICIPAL DE ADMINISTRACAO", "13/03/2006 - PORTARIA COLETIVA No 268/2006 - 30 DIAS DE FERIAS",
     "30/08/2006 - PROCESSO No 7205/2006 - REQUER CERTIDAO DE TEMPO DE SERVICO",
     "14/03/2007 - DECRETO No 1304/2007 - CONSIDERADO ESTAVEL", "16/03/2007 - LICENCA MEDICA DE 3 DIAS"],
    ["PORTARIA ADM No 2620 DE 28 DE JULHO DE 2023", "RESOLVE conceder 30 dias de ferias aos servidores relacionados"],
    ["Autos do Processo no 777/2023", "Requerente: SERVIDORA FICTICIA DE TESTE", "DO RELATORIO",
     "Trata-se do pedido de aposentadoria voluntaria por idade.", "E o parecer."],
    ["MINUTA (MEMORIA DE CALCULO)", "RESOLVE: conceder a servidora aposentadoria", "Media: R$ 1.746,21",
     "Parcela Unica de R$ 1.320,00"],
    ["PORTARIA No 045 DE 06 DE NOVEMBRO DE 2023", "O PRESIDENTE DO INSTITUTO FICTICIO RESOLVE:",
     "conceder aposentadoria voluntaria por idade com proventos proporcionais", "Vencimento R$ 1.320,00"],
    ["Diario Oficial do Municipio 15 de janeiro de 2024 - Ano XX", "PORTARIA No 045 DE 06 DE NOVEMBRO DE 2023"],
    ["TRIBUNAL DE CONTAS DO ESTADO FICTICIO", "ACORDAO No 067386/2024-PLENV", "1 PROCESSO: 206890-5/2024",
     "8 ACORDAO por unanimidade, por REGISTRO com arquivamento", "11 DATA DA SESSAO: 9 de setembro de 2024"],
]


def test_processo_inteiro(institution, master, client_for):
    c = client_for(master)
    content = _pdf_local(PAGINAS)
    up = SimpleUploadedFile("2023-Proc.777-Aposentadoria-Ficticia.pdf", content, content_type="application/pdf")
    jid = c.post(f"{URL}/leituras/", {"titulo": "Processo inteiro", "arquivos": [up]}, format="multipart").json()["id"]
    for _ in range(10):
        if c.post(f"{URL}/leituras/{jid}/ler/").json()["situacao"] != "LENDO":
            break
    job = c.get(f"{URL}/leituras/{jid}/").json()
    docs = job["arquivos"][0]["documentos"]
    tipos = [(d["tipo"], d["pagina_inicial"], d["pagina_final"]) for d in docs]
    assert tipos == [("CAPA_PROCESSO", 1, 1), ("REQUERIMENTO", 2, 2), ("DECLARACAO_ACUMULACAO", 3, 3),
                     ("HISTORICO_FUNCIONAL", 4, 5), ("PORTARIA_OUTRA", 6, 6), ("PARECER", 7, 7),
                     ("MEMORIA_CALCULO", 8, 8), ("ATO", 9, 9), ("PUBLICACAO", 10, 10), ("DECISAO_TCE", 11, 11)], tipos
    val = {f["chave"]: f["valor"] for d in docs for f in d["campos"]}
    assert val["processo.numero"] == "777/2023" and val["tce.processo"] == "206890-5/2024"
    assert val["ato.numero"] == "045/2023" and val["ato.data"] == "2023-11-06" and val["ato.valor_proventos"] == "1320.00"
    assert val["publicacao.data"] == "2024-01-15" and val["calculo.valor_total"] == "1320.00"
    assert val["tce.acordao"] == "067386/2024" and val["tce.data_julgamento"] == "2024-09-09"
    assert val["tce.resultado"] == "LEGAL"

    # na aplicação: cada tipo vira um PDF com as suas folhas (o processo inteiro também é guardado)
    parts = _parts_by_type(docs)
    assert parts["FICHA_FUNC"] == [(4, 5)] and parts["ATO"] == [(8, 8), (9, 9), (10, 10)]
    assert pymupdf.open(stream=_split_pdf(content, parts["ATO"]), filetype="pdf").page_count == 3
