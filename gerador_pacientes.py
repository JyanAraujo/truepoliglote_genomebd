import pandas as pd
import random

SEED = 42

#(idade_min, idade_max, peso, letalidade_base)
FAIXAS = [
    (0, 14, 0.17, 0.63),
    (15, 44, 0.62, 0.69),
    (45, 80, 0.21, 0.82),
]

#categoria clinica: (peso, ajuste de letalidade)
CLINICA = {
    "febril_inespecifico": (0.30, -0.04),
    "gastrointestinal": (0.50, 0.00),
    "hemorragico": (0.20, +0.06),
}

#fracao dos casos com desfecho conhecido
P_DESFECHO_CONHECIDO = 0.75

#funcao que gera os pacientes a partir do id_genoma
#aleatoriza sexo por 50%, idade, letalidade, condicao clinica
def gera_paciente(id_genoma: str, seed: int = SEED) -> dict:

    rng = random.Random(f"{seed}:{id_genoma}")

    sexo = "F" if rng.random() < 0.5 else "M"

    idade_min, idade_max, _, letalidade = rng.choices(
        FAIXAS,
        weights=[f[2] for f in FAIXAS]
    )[0]

    idade = rng.randint(idade_min, idade_max)

    clinica = rng.choices(
        list(CLINICA),
        weights=[v[0] for v in CLINICA.values()]
    )[0]

    p_obito = min(
        max(letalidade + CLINICA[clinica][1], 0.0),
        1.0
    )

    if rng.random() > P_DESFECHO_CONHECIDO:
        desfecho = "desconhecido"
    else:
        desfecho = (
            "obito" if rng.random() < p_obito
            else "recuperado"
        )

    return {
        "codigo_sintetico": id_genoma,
        "sexo": sexo,
        "idade": idade,
        "clinica": clinica,
        "desfecho": desfecho
    }


#carrega metadados para aplicar funcao em id_genoma
metadata = pd.read_csv("ebola_metadata_preparado.csv")

#corre a funcao por id_genoma em metadata
pacientes = pd.DataFrame([
    gera_paciente(strain)
    for strain in metadata["strain"].dropna().unique()
])

#grava tabela
pacientes.to_csv(
    "ebola_pacientes_sinteticos.csv",
    index=False
)