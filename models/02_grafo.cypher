// =====================================================================
// 02_grafo.cypher  |  Parte de GRAFO do poliglota (Neo4j 5 Community)
// Modelo: árvore filogenética
//   (:No:Ancestral {id_no})                          nó interno
//   (:No:Genoma {id_no, id_genoma, nome_cientifico, variante})   folha
//   (pai)-[:RAMO {comprimento}]->(filho)
// =====================================================================

CREATE CONSTRAINT no_id_unico IF NOT EXISTS
FOR (n:No) REQUIRE n.id_no IS UNIQUE;

CREATE CONSTRAINT genoma_id_unico IF NOT EXISTS
FOR (g:Genoma) REQUIRE g.id_genoma IS UNIQUE;

CREATE INDEX genoma_variante IF NOT EXISTS
FOR (g:Genoma) ON (g.variante);
