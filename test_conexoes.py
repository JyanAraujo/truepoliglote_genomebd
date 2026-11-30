"""Testa a conexão com os três bancos do poliglota (Postgres, Redis, Neo4j)."""
import os

from dotenv import load_dotenv

load_dotenv()


def testa_postgres():
    import psycopg

    with psycopg.connect(
        host="localhost",
        port=5432,
        dbname=os.getenv("POSTGRES_DB"),
        user=os.getenv("POSTGRES_USER"),
        password=os.getenv("POSTGRES_PASSWORD"),
    ) as conn:
        versao = conn.execute("SELECT version()").fetchone()[0]
        print(f"  {versao}")


def testa_redis():
    import redis

    r = redis.Redis(host="localhost", port=6379, decode_responses=True)
    r.set("teste:id_genoma", "ACGTACGT")
    print(f"  GET -> {r.get('teste:id_genoma')}")
    r.delete("teste:id_genoma")


def testa_neo4j():
    from neo4j import GraphDatabase

    auth = (os.getenv("NEO4J_USER", "neo4j"), os.getenv("NEO4J_PASSWORD"))
    with GraphDatabase.driver("bolt://localhost:7687", auth=auth) as driver:
        driver.verify_connectivity()
        registros, _, _ = driver.execute_query("RETURN 'ok' AS msg")
        print(f"  Cypher -> {registros[0]['msg']}")


if __name__ == "__main__":
    for nome, funcao in [
        ("PostgreSQL", testa_postgres),
        ("Redis", testa_redis),
        ("Neo4j", testa_neo4j),
    ]:
        print(f"[{nome}]")
        try:
            funcao()
            print("  OK\n")
        except Exception as erro:
            print(f"  FALHOU: {erro}\n")
