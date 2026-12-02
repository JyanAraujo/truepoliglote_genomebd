import hashlib
import os
import sys
import time
from pathlib import Path

import pandas as pd
import redis
from Bio import SeqIO
from dotenv import load_dotenv

load_dotenv()

# ---------------- configuração ----------------
MANIFESTO = Path("dados/fastas_manifesto.tsv")
PREFIXO = "genoma:"
TAMANHO_LOTE = 200
# -----------------------------------------------


def chave(id_genoma: str) -> str:
    return f"{PREFIXO}{id_genoma}"


def le_fasta(caminho: str):
    """Devolve (header, sequencia em maiúsculas) ou None se o arquivo for inválido."""
    registro = next(SeqIO.parse(str(caminho), "fasta"), None)
    if registro is None:
        return None
    sequencia = str(registro.seq).upper()
    if not sequencia:
        return None
    return registro.description, sequencia


def sha256(texto: str) -> str:
    return hashlib.sha256(texto.encode()).hexdigest()


def main():
    if not MANIFESTO.exists():
        sys.exit(f"Manifesto não encontrado: {MANIFESTO}. Rode baixar_fastas.py antes.")

    r = redis.Redis(
        host=os.getenv("REDIS_HOST", "localhost"),
        port=int(os.getenv("REDIS_PORT", "6379")),
        decode_responses=True,
    )
    r.ping()

    if r.config_get("appendonly").get("appendonly") != "yes":
        print("AVISO: persistência AOF desligada; os dados somem se o Redis reiniciar.\n")

    manifesto = pd.read_csv(MANIFESTO, sep="\t", dtype=str)
    print(f"{len(manifesto)} genomas no manifesto\n")

    esperado = {}   # id_genoma -> sha256 (pra conferir depois)
    invalidos = []
    inicio = time.perf_counter()

    for ini in range(0, len(manifesto), TAMANHO_LOTE):
        pipe = r.pipeline(transaction=False)
        for linha in manifesto.iloc[ini : ini + TAMANHO_LOTE].to_dict("records"):
            id_genoma = linha["id_genoma"]
            lido = le_fasta(linha["arquivo"])
            if lido is None:
                invalidos.append(id_genoma)
                continue
            header, sequencia = lido
            hash_seq = sha256(sequencia)
            esperado[id_genoma] = hash_seq
            pipe.hset(
                chave(id_genoma),
                mapping={
                    "header": header,
                    "sequencia": sequencia,
                    "tamanho_pb": len(sequencia),
                    "sha256": hash_seq,
                    "accession": linha["accession"],
                },
            )
        pipe.execute()
        print(f"  carregados {min(ini + TAMANHO_LOTE, len(manifesto))}/{len(manifesto)}")

    tempo = time.perf_counter() - inicio
    print(f"\nCarga: {len(esperado)} genomas em {tempo:.2f}s "
          f"({len(esperado) / tempo:.0f} genomas/s)")

    # --- conferência: relê do Redis e compara o hash com o do arquivo ---
    ids = list(esperado)
    divergentes = []
    for ini in range(0, len(ids), TAMANHO_LOTE):
        lote = ids[ini : ini + TAMANHO_LOTE]
        pipe = r.pipeline(transaction=False)
        for id_genoma in lote:
            pipe.hget(chave(id_genoma), "sequencia")
        for id_genoma, sequencia in zip(lote, pipe.execute()):
            if sequencia is None or sha256(sequencia) != esperado[id_genoma]:
                divergentes.append(id_genoma)

    # --- chaves no Redis que não estão no manifesto (sobras) ---
    no_redis = {k[len(PREFIXO):] for k in r.scan_iter(match=f"{PREFIXO}*", count=1000)}
    sobras = no_redis - set(manifesto["id_genoma"])

    print(f"Conferência: {len(ids) - len(divergentes)}/{len(ids)} sequências idênticas ao arquivo")
    print(f"Chaves '{PREFIXO}*' no Redis: {len(no_redis)} | fora do manifesto: {len(sobras)}")
    print(f"Memória usada pelo Redis: {r.info('memory')['used_memory_human']}")
    if invalidos:
        print(f"FASTAs inválidos/vazios ignorados: {invalidos[:5]}{' ...' if len(invalidos) > 5 else ''}")
    if divergentes:
        print(f"ATENÇÃO, divergentes: {divergentes[:5]}")
    if sobras:
        print(f"Exemplos de sobras (não apagadas): {sorted(sobras)[:5]}")


if __name__ == "__main__":
    main()