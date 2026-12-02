import os
import re
import sys
import time
from pathlib import Path

import pandas as pd
from Bio import Entrez, SeqIO
from dotenv import load_dotenv

load_dotenv()

# ---------------- configuração ----------------
TSV = Path("metadados_ebola/nextstrain_ebola_ebov-2013_metadata.tsv")
COL_ID = "strain"          # vira o id_genoma
COL_ACC = "accession"      # accession do NCBI
PASTA_SAIDA = Path("dados/fastas")
MANIFESTO = Path("dados/fastas_manifesto.tsv")
FALTANDO = Path("dados/fastas_faltando.txt")
TAMANHO_LOTE = 100         # accessions por requisição
PAUSA = 0.4                # segundos entre requisições (limite sem API key: 3/s)
# -----------------------------------------------

Entrez.email = os.getenv("NCBI_EMAIL", "")
if os.getenv("NCBI_API_KEY"):
    Entrez.api_key = os.getenv("NCBI_API_KEY")

REGEX_ACCESSION = re.compile(r"^[A-Z]{1,2}_?\d{5,9}$")


def normaliza_id(nome) -> str:
    """Mesma regra da ingestão: tira espaços das pontas e troca espaço por '_'."""
    return re.sub(r"\s+", "_", str(nome).strip())


def nome_seguro(id_genoma: str) -> str:
    """Nome de arquivo seguro (não muda ids que só tenham letras, números, _ . -)."""
    return re.sub(r"[^\w.\-]", "_", id_genoma)


def limpa_accession(valor):
    """'KJ660348.1' -> 'KJ660348'. Devolve None se não parecer uma accession."""
    if valor is None or (isinstance(valor, float) and pd.isna(valor)):
        return None
    acc = str(valor).strip().split(".")[0]
    return acc if REGEX_ACCESSION.match(acc) else None


def caminho_fasta(id_genoma: str) -> Path:
    return PASTA_SAIDA / f"{nome_seguro(id_genoma)}.fasta"


def baixa_lote(accessions, tentativas=3):
    for t in range(tentativas):
        try:
            handle = Entrez.efetch(
                db="nuccore", id=",".join(accessions), rettype="fasta", retmode="text"
            )
            registros = list(SeqIO.parse(handle, "fasta"))
            handle.close()
            return registros
        except Exception as erro:
            espera = 2 ** (t + 1)
            print(f"  erro ({erro}); tentando de novo em {espera}s...")
            time.sleep(espera)
    return []


def gera_manifesto(ids_acc):
    """Varre os FASTAs existentes e confere o que realmente está em disco."""
    linhas = []
    for id_genoma, acc in ids_acc:
        caminho = caminho_fasta(id_genoma)
        if not caminho.exists():
            continue
        registro = next(SeqIO.parse(str(caminho), "fasta"), None)
        if registro is None or len(registro.seq) == 0:
            continue
        partes = registro.id.split(".")
        linhas.append(
            {
                "id_genoma": id_genoma,
                "accession": acc,
                "versao": partes[1] if len(partes) > 1 else "",
                "tamanho_pb": len(registro.seq),
                "arquivo": str(caminho),
            }
        )
    pd.DataFrame(linhas).to_csv(MANIFESTO, sep="\t", index=False)
    return len(linhas)


def main():
    if not Entrez.email:
        sys.exit("Defina NCBI_EMAIL no .env (o NCBI exige um e-mail de contato).")

    limite = int(sys.argv[1]) if len(sys.argv) > 1 else None
    meta = pd.read_csv(TSV, sep="\t", dtype=str)
    for coluna in (COL_ID, COL_ACC):
        if coluna not in meta.columns:
            sys.exit(f"Coluna '{coluna}' não existe no TSV. Colunas: {list(meta.columns)}")
    if limite:
        meta = meta.head(limite)

    # id_genoma -> accession (e o inverso, que pode ter repetição)
    ids_acc = []
    acc_para_ids = {}
    invalidos = []
    ids_vistos = set()
    for strain, bruto in zip(meta[COL_ID], meta[COL_ACC]):
        if pd.isna(strain):
            continue
        id_genoma = normaliza_id(strain)
        if id_genoma in ids_vistos:
            print(f"  aviso: id repetido ignorado: {id_genoma}")
            continue
        ids_vistos.add(id_genoma)
        acc = limpa_accession(bruto)
        if acc is None:
            invalidos.append((id_genoma, bruto))
            continue
        ids_acc.append((id_genoma, acc))
        acc_para_ids.setdefault(acc, []).append(id_genoma)

    print(f"{len(ids_acc)} genomas com accession válida | {len(invalidos)} sem accession válida")
    print("Prévia:", ids_acc[:3], "\n")

    PASTA_SAIDA.mkdir(parents=True, exist_ok=True)

    pendentes = [
        acc
        for acc, ids in acc_para_ids.items()
        if not all(caminho_fasta(i).exists() for i in ids)
    ]
    print(f"{len(pendentes)} accessions para baixar "
          f"({len(acc_para_ids) - len(pendentes)} já estavam em disco)\n")

    baixados = set()
    for inicio in range(0, len(pendentes), TAMANHO_LOTE):
        lote = pendentes[inicio : inicio + TAMANHO_LOTE]
        print(f"Lote {inicio // TAMANHO_LOTE + 1}: {len(lote)} accessions")
        for registro in baixa_lote(lote):
            acc = registro.id.split(".")[0]
            if len(registro.seq) == 0:
                continue
            for id_genoma in acc_para_ids.get(acc, []):
                SeqIO.write(registro, caminho_fasta(id_genoma), "fasta")
            baixados.add(acc)
        time.sleep(PAUSA)

    faltando = [a for a in pendentes if a not in baixados]
    total = gera_manifesto(ids_acc)
    print(f"\nBaixados agora: {len(baixados)} | Não encontrados: {len(faltando)}")
    print(f"Manifesto: {total} FASTAs válidos em disco -> {MANIFESTO}")

    if faltando or invalidos:
        with open(FALTANDO, "w") as f:
            f.writelines(f"{a}\n" for a in faltando)
            f.writelines(
                f"SEM_ACCESSION_VALIDA\t{i}\t{'' if pd.isna(b) else b}\n"
                for i, b in invalidos
            )
        print(f"Pendências salvas em {FALTANDO}")


if __name__ == "__main__":
    main()