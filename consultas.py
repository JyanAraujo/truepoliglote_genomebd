import os
import sys
import time

import psycopg
import redis
from dotenv import load_dotenv
from neo4j import GraphDatabase
from psycopg.rows import dict_row

load_dotenv()

# ---------------- parâmetros ----------------
PREFIXO = "genoma:"
SALTOS = 3          # até quantos ramos subir/descer na árvore nas consultas de grafo
IDADE_MIN = 15      # filtro de paciente na consulta cruzada
TAM_MOTIVO = 15     # tamanho (em letras) do trecho de sequência buscado
# --------------------------------------------


def chave(id_genoma):
    return f"{PREFIXO}{id_genoma}"


def mostra(linhas, limite=8):
    if not linhas:
        print("   (sem resultados)")
        return
    for linha in linhas[:limite]:
        print("   ", linha)
    if len(linhas) > limite:
        print(f"    ... +{len(linhas) - limite} linhas")


def cypher(ctx, consulta, **parametros):
    registros, _, _ = ctx.neo.execute_query(consulta, parameters_=parametros)
    return [registro.data() for registro in registros]


def sql(ctx, consulta, params=None):
    return ctx.pg.execute(consulta, params).fetchall()


def procura_motivo(r, chaves, motivo, lote=200):
    """Varredura: baixa cada sequência e procura o trecho no Python."""
    achados = {}
    for i in range(0, len(chaves), lote):
        parte = chaves[i : i + lote]
        pipe = r.pipeline(transaction=False)
        for k in parte:
            pipe.hget(k, "sequencia")
        for k, sequencia in zip(parte, pipe.execute()):
            posicao = sequencia.find(motivo) if sequencia else -1
            if posicao >= 0:
                achados[k[len(PREFIXO):]] = posicao
    return achados


# =====================================================================
# REDIS (chave-valor)
# =====================================================================

def q1_busca_pontual(ctx):
    # OBJETIVO: dado um id_genoma, recuperar os dados dele e o tamanho da sequência.
    # MODELO:   KV. Acesso direto pela chave, sem varrer nada: é o ponto forte do Redis.
    #           HSTRLEN devolve o tamanho SEM transferir as ~19 mil letras.
    campos = ctx.r.hmget(chave(ctx.id), "accession", "tamanho_pb", "header")
    if not any(campos):
        print("   id não encontrado no Redis (carga do KV feita?)")
        return
    print(f"   accession={campos[0]} | tamanho_pb={campos[1]} | header={campos[2]}")
    print(f"   HSTRLEN sequencia = {ctx.r.hstrlen(chave(ctx.id), 'sequencia')} bytes")


def q2_motivo_varredura(ctx):
    # OBJETIVO: achar quais genomas contêm um trecho de sequência (motivo).
    # MODELO:   KV. O Redis não procura DENTRO de um valor; a busca vira VARREDURA feita
    #           pela aplicação (todas as sequências descem para o Python).
    #           Esta é a limitação do KV: o tempo cresce com o número de genomas.
    # NOTA:     o motivo é um trecho do próprio genoma de exemplo; como o ebola é muito
    #           conservado, é normal que apareça em quase todos os genomas.
    print(f"   motivo={ctx.motivo} | genomas varridos={len(ctx.chaves_redis)}")
    achados = procura_motivo(ctx.r, ctx.chaves_redis, ctx.motivo)
    print(f"   genomas com o motivo: {len(achados)}")
    mostra(list(achados.items()), 5)


# =====================================================================
# POSTGRESQL (relacional)
# =====================================================================

def q3_genomas_por_local(ctx):
    # OBJETIVO: quantos genomas por país/divisão (visão geográfica da amostragem).
    # MODELO:   Relacional. JOIN + agregação: o que o SQL faz melhor.
    mostra(sql(ctx, """
        SELECT gt.pais, gt.divisao, COUNT(*) AS n
        FROM genoma g JOIN geo_time gt USING (id_localidade)
        GROUP BY gt.pais, gt.divisao
        ORDER BY n DESC
        LIMIT 10"""))


def q4_serie_temporal(ctx):
    # OBJETIVO: evolução das coletas ao longo do tempo (genomas por mês).
    # MODELO:   Relacional. Filtro e agrupamento por data (usa o tipo DATE).
    #           Datas incompletas ficam NULL em data_coleta (o texto original
    #           continua em data_original) e são ignoradas aqui.
    mostra(sql(ctx, """
        SELECT date_trunc('month', data_coleta)::date AS mes, COUNT(*) AS n
        FROM genoma
        WHERE data_coleta IS NOT NULL
        GROUP BY 1
        ORDER BY 1
        LIMIT 12"""))


def q5_letalidade_por_faixa(ctx):
    # OBJETIVO: letalidade por faixa etária (entre pacientes com desfecho conhecido).
    # MODELO:   Relacional. Cruza genoma e paciente por chave estrangeira.
    # ATENÇÃO:  pacientes SINTÉTICOS; serve para testar a consulta, não para concluir
    #           nada epidemiológico. Ajuste 'obito'/'recuperado' se usou outros rótulos.
    mostra(sql(ctx, """
        SELECT CASE WHEN p.idade < 15 THEN '0-14'
                    WHEN p.idade < 45 THEN '15-44' ELSE '45+' END AS faixa,
               COUNT(*) FILTER (WHERE p.desfecho IN ('obito', 'recuperado')) AS com_desfecho,
               COUNT(*) FILTER (WHERE p.desfecho = 'obito') AS obitos,
               ROUND(100.0 * COUNT(*) FILTER (WHERE p.desfecho = 'obito')
                     / NULLIF(COUNT(*) FILTER (WHERE p.desfecho IN ('obito', 'recuperado')), 0), 1)
                     AS letalidade_pct
        FROM genoma g JOIN paciente p USING (id_paciente)
        GROUP BY 1
        ORDER BY 1"""))


def q6_qualidade_da_carga(ctx):
    # OBJETIVO: auditar a carga: quantos genomas por status_ingestao e quantos ainda
    #           estão sem tamanho_pb (campo que vem do manifesto dos FASTAs).
    # MODELO:   Relacional. É a consulta que a rotina de reconciliação vai usar.
    mostra(sql(ctx, """
        SELECT status_ingestao, COUNT(*) AS n,
               COUNT(*) FILTER (WHERE tamanho_pb IS NULL) AS sem_tamanho
        FROM genoma
        GROUP BY 1
        ORDER BY 1"""))


# =====================================================================
# NEO4J (grafo)
# =====================================================================

def q7_tamanho_do_grafo(ctx):
    # OBJETIVO: conferir a carga da árvore (folhas, nós internos e ramos).
    # MODELO:   Grafo. As folhas devem bater com o número de genomas no Postgres.
    for rotulo, consulta in {
        "folhas (:Genoma)": "MATCH (g:Genoma) RETURN count(g) AS n",
        "ancestrais (:Ancestral)": "MATCH (a:Ancestral) RETURN count(a) AS n",
        "ramos [:RAMO]": "MATCH ()-[r:RAMO]->() RETURN count(r) AS n",
    }.items():
        print(f"   {rotulo}: {cypher(ctx, consulta)[0]['n']}")


def q8_caminho_ate_a_raiz(ctx):
    # OBJETIVO: caminho da raiz da árvore até o genoma, com número de ramos e distância
    #           evolutiva acumulada (soma dos comprimentos de ramo).
    # MODELO:   Grafo. Travessia de caminho de tamanho variável (*): num JOIN relacional
    #           isso exigiria uma CTE recursiva.
    mostra(cypher(ctx, """
        MATCH p = (raiz:Ancestral)-[:RAMO*]->(g:Genoma {id_genoma: $id})
        WHERE NOT EXISTS { ()-[:RAMO]->(raiz) }
        RETURN raiz.id_no AS raiz, length(p) AS ramos,
               reduce(d = 0.0, r IN relationships(p) | d + coalesce(r.comprimento, 0.0))
                 AS distancia_da_raiz""", id=ctx.id))


def q9_clados_acima(ctx):
    # OBJETIVO: para cada ancestral até N ramos acima do genoma, quantos genomas existem
    #           no clado dele (a subárvore). Mostra como os grupos vão crescendo.
    # MODELO:   Grafo. Sobe a árvore e desce de novo (subárvore) em uma só consulta.
    mostra(cypher(ctx, f"""
        MATCH (g:Genoma {{id_genoma: $id}})<-[:RAMO*1..{int(SALTOS)}]-(anc:Ancestral)
        WITH DISTINCT anc
        MATCH (anc)-[:RAMO*]->(f:Genoma)
        RETURN anc.id_no AS ancestral, count(DISTINCT f) AS genomas_no_clado
        ORDER BY genomas_no_clado""", id=ctx.id))


def q10_ancestral_comum(ctx):
    # OBJETIVO: ancestral comum mais recente (LCA) entre dois genomas, a pergunta típica
    #           de vigilância ("de onde essas duas variantes divergiram?").
    # MODELO:   Grafo. Dois caminhos subindo até um mesmo ancestral; vence o de menor
    #           número total de ramos (o mais recente).
    mostra(cypher(ctx, """
        MATCH (a:Genoma {id_genoma: $a})<-[p1:RAMO*]-(anc:Ancestral)-[p2:RAMO*]->(b:Genoma {id_genoma: $b})
        RETURN anc.id_no AS ancestral_comum, size(p1) AS ramos_ate_a, size(p2) AS ramos_ate_b
        ORDER BY size(p1) + size(p2)
        LIMIT 1""", a=ctx.id, b=ctx.outro))
    print(f"   (comparando '{ctx.id}' com '{ctx.outro}')")


# =====================================================================
# CONSULTAS CRUZADAS (id_genoma liga os motores)
# =====================================================================

def q11_vizinhos_filtrados(ctx):
    # OBJETIVO: "genomas filogeneticamente próximos do genoma de exemplo, com paciente
    #           de idade >= IDADE_MIN, e o tamanho da sequência de cada um".
    # MODELO:   GRAFO -> RELACIONAL -> KV (a consulta que justifica o poliglota).
    #           1) Neo4j acha os vizinhos na árvore e devolve uma lista de id_genoma.
    #           2) Postgres filtra essa lista por paciente e traz local e data.
    #           3) Redis busca em lote o tamanho da sequência dos que sobraram.
    #           Mede o tempo de cada etapa: onde o tempo vai é o resultado do benchmark.
    t0 = time.perf_counter()
    vizinhos = [x["id"] for x in cypher(ctx, f"""
        MATCH (a:Genoma {{id_genoma: $id}})<-[:RAMO*1..{int(SALTOS)}]-(anc:Ancestral)
              -[:RAMO*1..{int(SALTOS)}]->(v:Genoma)
        WHERE v.id_genoma <> $id
        RETURN DISTINCT v.id_genoma AS id""", id=ctx.id)]
    t1 = time.perf_counter()
    print(f"   1) Neo4j: {len(vizinhos)} vizinhos em até {SALTOS} ramos ({(t1 - t0) * 1000:.1f} ms)")

    linhas = sql(ctx, """
        SELECT g.id_genoma, gt.pais, gt.divisao, g.data_coleta, p.sexo, p.idade, p.desfecho
        FROM genoma g
        LEFT JOIN geo_time gt ON gt.id_localidade = g.id_localidade
        JOIN paciente p ON p.id_paciente = g.id_paciente
        WHERE g.id_genoma = ANY(%s) AND p.idade >= %s
        ORDER BY g.data_coleta NULLS LAST""", (vizinhos, IDADE_MIN))
    t2 = time.perf_counter()
    print(f"   2) Postgres: {len(linhas)} com idade >= {IDADE_MIN} ({(t2 - t1) * 1000:.1f} ms)")

    pipe = ctx.r.pipeline(transaction=False)
    for linha in linhas:
        pipe.hget(chave(linha["id_genoma"]), "tamanho_pb")
    tamanhos = pipe.execute()
    t3 = time.perf_counter()
    print(f"   3) Redis: tamanhos em lote ({(t3 - t2) * 1000:.1f} ms)")

    mostra([{**linha, "tamanho_pb": t} for linha, t in zip(linhas, tamanhos)], 5)


def q12_motivo_so_no_pais(ctx):
    # OBJETIVO: repetir a busca de motivo da consulta 2, mas só nos genomas do mesmo país
    #           do genoma de exemplo.
    # MODELO:   RELACIONAL -> KV. O SQL reduz o conjunto ANTES da varredura, então o Redis
    #           lê muito menos sequências. Compare o tempo com o da consulta 2: é o ganho
    #           de combinar um filtro barato com uma operação cara.
    if not ctx.pais:
        print("   país do genoma de exemplo não encontrado no Postgres")
        return
    ids = [x["id_genoma"] for x in sql(ctx, """
        SELECT g.id_genoma FROM genoma g JOIN geo_time gt USING (id_localidade)
        WHERE gt.pais = %s""", (ctx.pais,))]
    chaves = [chave(i) for i in ids]
    print(f"   país={ctx.pais} | genomas varridos={len(chaves)} (de {len(ctx.chaves_redis)} no Redis)")
    achados = procura_motivo(ctx.r, chaves, ctx.motivo)
    print(f"   genomas com o motivo: {len(achados)}")


# =====================================================================

def rodar(numero, titulo, modelos, funcao, ctx):
    print(f"[{numero}] {titulo}  ({modelos})")
    t0 = time.perf_counter()
    try:
        funcao(ctx)
    except Exception as erro:
        print(f"   FALHOU: {erro}")
    print(f"   tempo total: {(time.perf_counter() - t0) * 1000:.1f} ms\n")


class Contexto:
    pass


def escolhe_exemplo(ctx):
    """Prefere um genoma que exista no grafo E no Redis; senão, o primeiro do Redis."""
    try:
        for x in cypher(ctx, "MATCH (g:Genoma) RETURN g.id_genoma AS id ORDER BY id LIMIT 200"):
            if ctx.r.exists(chave(x["id"])):
                return x["id"]
    except Exception:
        pass
    return ctx.chaves_redis[0][len(PREFIXO):] if ctx.chaves_redis else None


def main():
    ctx = Contexto()
    ctx.r = redis.Redis(
        host=os.getenv("REDIS_HOST", "localhost"),
        port=int(os.getenv("REDIS_PORT", "6379")),
        decode_responses=True,
    )
    ctx.pg = psycopg.connect(
        host="localhost", port=5432,
        dbname=os.getenv("POSTGRES_DB"), user=os.getenv("POSTGRES_USER"),
        password=os.getenv("POSTGRES_PASSWORD"),
        row_factory=dict_row, autocommit=True,
    )
    ctx.neo = GraphDatabase.driver(
        "bolt://localhost:7687",
        auth=(os.getenv("NEO4J_USER", "neo4j"), os.getenv("NEO4J_PASSWORD")),
    )

    ctx.chaves_redis = list(ctx.r.scan_iter(match=f"{PREFIXO}*", count=1000))
    ctx.id = sys.argv[1] if len(sys.argv) > 1 else escolhe_exemplo(ctx)
    if not ctx.id:
        sys.exit("Nenhum genoma encontrado no Redis. Rode carregar_redis.py antes.")

    sequencia = ctx.r.hget(chave(ctx.id), "sequencia") or ""
    meio = len(sequencia) // 2
    ctx.motivo = sequencia[meio : meio + TAM_MOTIVO]

    try:
        outros = cypher(ctx, """
            MATCH (g:Genoma) WHERE g.id_genoma <> $id
            RETURN g.id_genoma AS id ORDER BY id DESC LIMIT 1""", id=ctx.id)
        ctx.outro = outros[0]["id"] if outros else None
    except Exception:
        ctx.outro = None
    try:
        linha = sql(ctx, """SELECT gt.pais FROM genoma g JOIN geo_time gt USING (id_localidade)
                            WHERE g.id_genoma = %s""", (ctx.id,))
        ctx.pais = linha[0]["pais"] if linha else None
    except Exception:
        ctx.pais = None

    print(f"Genoma de exemplo: {ctx.id} | {len(ctx.chaves_redis)} genomas no Redis\n")

    rodar(1, "Busca pontual por id", "Redis", q1_busca_pontual, ctx)
    rodar(2, "Motivo em todas as sequências (varredura)", "Redis", q2_motivo_varredura, ctx)
    rodar(3, "Genomas por país/divisão", "PostgreSQL", q3_genomas_por_local, ctx)
    rodar(4, "Coletas por mês", "PostgreSQL", q4_serie_temporal, ctx)
    rodar(5, "Letalidade por faixa etária (sintético)", "PostgreSQL", q5_letalidade_por_faixa, ctx)
    rodar(6, "Auditoria da carga", "PostgreSQL", q6_qualidade_da_carga, ctx)
    rodar(7, "Tamanho do grafo", "Neo4j", q7_tamanho_do_grafo, ctx)
    rodar(8, "Caminho da raiz até o genoma", "Neo4j", q8_caminho_ate_a_raiz, ctx)
    rodar(9, "Tamanho dos clados acima do genoma", "Neo4j", q9_clados_acima, ctx)
    rodar(10, "Ancestral comum mais recente", "Neo4j", q10_ancestral_comum, ctx)
    rodar(11, "Vizinhos na árvore + paciente + tamanho", "Neo4j -> Postgres -> Redis", q11_vizinhos_filtrados, ctx)
    rodar(12, "Motivo só nos genomas do mesmo país", "Postgres -> Redis", q12_motivo_so_no_pais, ctx)

    ctx.neo.close()
    ctx.pg.close()


if __name__ == "__main__":
    main()