
import os
import re
from io import StringIO

from Bio import Phylo
from neo4j import GraphDatabase


# ============================================================
# CONFIGURAÇÕES
# ============================================================

ARQUIVO = "nextstrain_ebola_ebov-2013_timetree.nexus"

URI = os.getenv("NEO4J_URI", "bolt://localhost:7687")
USUARIO = os.getenv("NEO4J_USER", "neo4j")
SENHA = os.environ["NEO4J_PASSWORD"]

NOME_CIENTIFICO = "Orthoebolavirus zairense"

TAMANHO_LOTE = 500


# ============================================================
# 1. LEITURA DA ÁRVORE
# ============================================================

with open(ARQUIVO, "r", encoding="utf-8") as arquivo:
    conteudo = arquivo.read()

# Extrai a árvore Newick do bloco NEXUS.
newick = conteudo.split("tree one =", 1)[1].split(";", 1)[0]
newick = newick.strip() + ";"

# Usamos o parser Newick diretamente para preservar
# os nomes dos nós internos e seus comentários.
arvore = Phylo.read(StringIO(newick), "newick")


# ============================================================
# 2. EXTRAÇÃO DAS ANOTAÇÕES
# ============================================================

def extrair_anotacoes(comentario):

    if not comentario:
        return {}

    anotacoes = {}

    # Captura valores simples e listas entre chaves.
    padrao = r"([A-Za-z0-9_]+)=({[^}]*}|[^,]+)"

    for chave, valor in re.findall(padrao, comentario):

        valor = valor.strip()

        if valor.startswith("{") and valor.endswith("}"):

            conteudo_lista = valor[1:-1]

            anotacoes[chave] = [
                float(x.strip())
                for x in conteudo_lista.split(",")
            ]

        elif chave in ("num_date", "div"):

            anotacoes[chave] = float(valor)

        else:

            anotacoes[chave] = valor

    # Mantemos apenas as propriedades que queremos armazenar.
    campos = [
        "num_date",
        "num_date_CI",
        "country",
        "division",
        "div"
    ]

    return {
        chave: valor
        for chave, valor in anotacoes.items()
        if chave in campos
    }


# ============================================================
# 3. CONSTRUÇÃO DOS NÓS E RELAÇÕES
# ============================================================

nos_ancestrais = []
nos_genomas = []
ramos = []

# Identificadores próprios para cada nó.
ids = {}

for clade in arvore.find_clades(order="preorder"):

    anotacoes = extrair_anotacoes(clade.comment)

    if clade.is_terminal():

        nome = clade.name

        if not nome:
            raise ValueError("Encontrada folha sem identificador.")

        id_no = f"G_{nome}"

        registro = {
            "id_no": id_no,
            "id_genoma": nome,
            "nome_cientifico": NOME_CIENTIFICO,
            **anotacoes
        }

        nos_genomas.append(registro)

    else:

        nome = clade.name

        if not nome:
            raise ValueError("Encontrado nó ancestral sem identificador.")

        id_no = f"A_{nome}"

        registro = {
            "id_no": id_no,
            **anotacoes
        }

        nos_ancestrais.append(registro)

    ids[id(clade)] = id_no


# Cria as relações pai -> filho.
for pai in arvore.find_clades(order="preorder"):

    for filho in pai.clades:

        if filho.branch_length is None:
            raise ValueError(
                f"Ramo sem comprimento: {ids[id(filho)]}"
            )

        ramos.append({
            "pai": ids[id(pai)],
            "filho": ids[id(filho)],
            "comprimento": float(filho.branch_length)
        })


# Verificações antes da conexão.
assert len(nos_genomas) == 1493
assert len(nos_ancestrais) == 1156
assert len(ramos) == 2648

print("Árvore carregada:")
print("Genomas:", len(nos_genomas))
print("Ancestrais:", len(nos_ancestrais))
print("Ramos:", len(ramos))


# ============================================================
# 4. FUNÇÕES DE INSERÇÃO EM LOTES
# ============================================================

def inserir_ancestrais(tx, lote):

    tx.run("""
        UNWIND $rows AS row

        MERGE (n:No:Ancestral {id_no: row.id_no})

        SET n += row
    """, rows=lote).consume()


def inserir_genomas(tx, lote):

    tx.run("""
        UNWIND $rows AS row

        MERGE (n:No:Genoma {id_no: row.id_no})

        SET n += row
    """, rows=lote).consume()


def inserir_ramos(tx, lote):

    tx.run("""
        UNWIND $rows AS row

        MATCH (pai:No {id_no: row.pai})
        MATCH (filho:No {id_no: row.filho})

        MERGE (pai)-[r:RAMO]->(filho)

        SET r.comprimento = row.comprimento
    """, rows=lote).consume()


def executar_lotes(session, dados, funcao):

    for inicio in range(0, len(dados), TAMANHO_LOTE):

        lote = dados[inicio:inicio + TAMANHO_LOTE]

        session.execute_write(funcao, lote)

        print(
            f"Processados {min(inicio + TAMANHO_LOTE, len(dados))}"
            f"/{len(dados)}"
        )


# ============================================================
# 5. CONEXÃO E INGESTÃO
# ============================================================

driver = GraphDatabase.driver(
    URI,
    auth=(USUARIO, SENHA)
)

try:

    driver.verify_connectivity()

    with driver.session() as session:

        print("\nInserindo ancestrais...")
        executar_lotes(
            session,
            nos_ancestrais,
            inserir_ancestrais
        )

        print("\nInserindo genomas...")
        executar_lotes(
            session,
            nos_genomas,
            inserir_genomas
        )

        print("\nInserindo relações filogenéticas...")
        executar_lotes(
            session,
            ramos,
            inserir_ramos
        )

    print("\nIngestão concluída!")

finally:

    driver.close()
