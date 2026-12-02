CREATE TABLE IF NOT EXISTS patogeno (
	id_patogeno	SERIAL PRIMARY KEY,
	nome_cientifico	TEXT NOT NULL UNIQUE,
	nome_popular	TEXT
);


CREATE TABLE IF NOT EXISTS geo_time (
	id_localidade SERIAL PRIMARY KEY,
	pais	TEXT NOT NULL,
	divisao	TEXT
);


CREATE TABLE IF NOT EXISTS paciente (
	id_paciente	SERIAL PRIMARY KEY,
	sexo	CHAR(1) CHECK (sexo IN ('F', 'M', '0')),
	idade	INTEGER CHECK (idade BETWEEN 0 AND 120),
	clinica	TEXT,
	desfecho	TEXT
);


CREATE TABLE IF NOT EXISTS genoma (
	id_genoma	TEXT PRIMARY KEY,
	accession	TEXT NOT NULL,
	id_patogeno	INTEGER NOT NULL REFERENCES patogeno (id_patogeno),
	variante	TEXT,
	tamanho_pb	INTEGER,
	data_coleta	DATE,
	data_original	TEXT,
	id_localidade	INTEGER REFERENCES geo_time (id_localidade),
	id_paciente	INTEGER	REFERENCES paciente (id_paciente),
	status_ingestao	TEXT NOT NULL DEFAULT 'pendente' CHECK (status_ingestao IN ('pendente', 'completo', 'inconsistente')),
	criado	TIMESTAMP NOT NULL DEFAULT now()
);


CREATE INDEX IF NOT EXISTS idx_genoma_accession	ON genoma (accession);
CREATE INDEX IF NOT EXISTS idx_genoma_variante	ON genoma (variante);
CREATE INDEX IF NOT EXISTS idx_genoma_data 	ON genoma (data_coleta);
CREATE INDEX IF NOT EXISTS idx_genoma_geo_time	ON genoma (id_localidade);
CREATE INDEX IF NOT EXISTS idx_genoma_paciente	ON genoma (id_paciente);
CREATE INDEX IF NOT EXISTS idx_genoma_status	ON genoma (status_ingestao);


