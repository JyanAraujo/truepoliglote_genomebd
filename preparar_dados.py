import pandas as pd

dados = pd.read_csv("metadados_ebola/nextstrain_ebola_ebov-2013_metadata.tsv", sep = '\t')

#seleciona somente os campos utilizados no relacional
metadata = dados[
    [
        "strain",
        "date",
        "country",
        "division",
        "accession"
    ]
].copy()

#remove registros sem identificador de amostra
metadata = metadata.dropna(subset=["strain"])

#converte datas
metadata["date"] = pd.to_datetime(
    metadata["date"],
    errors="coerce"
)

#padroniza campos textuais
for coluna in ["strain", "country", "division", "accession"]:
    metadata[coluna] = metadata[coluna].astype("string").str.strip()

#exporta arquivo preparado
metadata.to_csv(
    "ebola_metadata_preparado.csv",
    index=False
)