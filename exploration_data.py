import pandas as pd
import dendropy

#carregando metadados e conferindo colunas, tamanho, etc
meta = pd.read_csv("./metadados_ebola/nextstrain_ebola_ebov-2013_metadata.tsv", sep = "\t")
print(meta.shape)
print(meta.columns.tolist())
print(meta.head())


#carregando arvore filogenetica e conferindo tamanho e qte de nos
tree = dendropy.Tree.get(path = "./grafos_ebola/nextstrain_ebola_ebov-2013_timetree.nexus", 
schema = "nexus",
preserve_underscores = True)
print("Folhas:", len(tree.leaf_nodes()))
print("Nos internos:", len(tree.internal_nodes()))


#verificando se os ids sao os mesmos em metadados e grafo
#definindo folhas
leafs = [f.taxon.label for f in tree.leaf_nodes()]

print("Total de folhas:", len(leafs))


#criando objeto com nomes do grafo
names_graph = []
for name in leafs:
    names_graph.append(name)


#separando nomes de matadados
names_meta = []
for name1 in meta["strain"]:
    names_meta.append(name1)


#verificando igualdade
if names_graph == names_meta:
    print("iguais")
else:
    print("nao iguais")
    print("tamanho grafo", len(names_graph))
    print("tamanho meta", len(names_meta)) #deu diferente


#verificando o que esta em desacordo
set_graph = set(names_graph)
set_meta = set(names_meta)

print("somente grafo:", len(set_graph - set_meta))
print("somente meta:", len(set_meta - set_graph))
print("em comum:", len(set_graph & set_meta))

print("nomes unicos grafo:", sorted(set_graph - set_meta)[:5])
print("nomes unicos meta:", sorted(set_meta - set_graph)[:5]) #os diferntes tem "_" entre os ids)


#para corrigir os ids e so modificar o .get da arvore la em cima
#adicionar argumento "preserve_underscores = True"

#depois de modificar a chamada do grafo, conferir se a ordem é a mesma

if names_graph == names_meta:
    print('Igual') #esta na mesma ordem
else:
    print('nao igual')


#entao podemos utilizar os links em metadados para puxar 
#os genomas de cada folha presente em grafo
#ou seja, podemos definir names_graph e names_meta como chave primaria
#para os 3 modelos do banco de dados: "id_genoma"
