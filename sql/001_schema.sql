CREATE EXTENSION IF NOT EXISTS vector;

-- Справочник контрагентов: сопоставление сущности по ИНН/КПП, а не по строке названия
CREATE TABLE IF NOT EXISTS counterparties (
    cp_id bigserial PRIMARY KEY,
    inn text NOT NULL,
    kpp text,
    name text NOT NULL,
    alias text NOT NULL, -- ключ для разбора вопроса
    UNIQUE (inn, kpp)
);

-- Слой документов. Три даты раздельно: документа, отгрузки, загрузки.
CREATE TABLE IF NOT EXISTS documents (
  doc_id        bigserial PRIMARY KEY,
  external_id   text NOT NULL UNIQUE,      -- идемпотентность повторной загрузки
  content_hash  text NOT NULL,             -- хеш содержимого: ловим повторные сканы
  doc_type      text NOT NULL,             -- invoice_payment|upd1|upd2|torg12|sf|sf_advance|ukd|ttn|tn
  doc_role      text NOT NULL,             -- payment_request|primary|vat|transport|correction
  cp_id         bigint NOT NULL REFERENCES counterparties(cp_id),
  number        text NOT NULL,
  doc_date      date NOT NULL,
  shipment_date date,                      -- дата признания суммы; у счёта её нет
  loaded_at     timestamptz NOT NULL DEFAULT now(),
  status        text NOT NULL DEFAULT 'recognized',
  net           numeric(18,2),
  vat           numeric(18,2),
  vat_rate      numeric(5,2),
  version       int NOT NULL DEFAULT 1,
  supersedes    bigint REFERENCES documents(doc_id),   -- исправленный заменяет исходный
  corrects      bigint REFERENCES documents(doc_id),   -- УКД даёт дельту
  base_number   text,                      -- «по счёту №…» / ссылка на первичный документ
  body          text NOT NULL,
  embedding     vector(64) NOT NULL,       -- синтетический детерминированный эмбеддинг
  tsv           tsvector GENERATED ALWAYS AS (to_tsvector('russian'::regconfig, body)) STORED
);

CREATE INDEX IF NOT EXISTS documents_tsv_idx ON documents USING gin (tsv);

CREATE INDEX IF NOT EXISTS documents_attr_idx ON documents (cp_id, shipment_date);
-- ANN-индекса НЕТ намеренно: на этом масштабе точный KNN по префильтру дешевле и стабильнее.

-- Слой операций: одна хозяйственная поставка
CREATE TABLE IF NOT EXISTS operations (
    op_id bigserial PRIMARY KEY,
    op_key text NOT NULL UNIQUE, -- детерминированный бизнес-ключ
    cp_id bigint NOT NULL REFERENCES counterparties (cp_id),
    shipment_date date NOT NULL
);

-- Типизированные рёбра графа документов с правилом и уверенностью
CREATE TABLE IF NOT EXISTS doc_links (
    src_doc_id bigint NOT NULL REFERENCES documents (doc_id),
    dst_doc_id bigint NOT NULL REFERENCES documents (doc_id),
    link_type text NOT NULL, -- basis_for|accompanies|vat_companion|supersedes|corrects|duplicate_scan
    rule_id text NOT NULL,
    confidence numeric(4, 3) NOT NULL,
    PRIMARY KEY (
        src_doc_id,
        dst_doc_id,
        link_type
    )
);

CREATE TABLE IF NOT EXISTS operation_documents (
    op_id bigint NOT NULL REFERENCES operations (op_id) ON DELETE CASCADE,
    doc_id bigint NOT NULL REFERENCES documents (doc_id),
    role text NOT NULL, -- authoritative|supporting
    PRIMARY KEY (op_id, doc_id)
);

-- Слой фактов: одна строка на операцию и вид факта. UNIQUE физически не даёт задвоить.
CREATE TABLE IF NOT EXISTS amount_fact (
    fact_id bigserial PRIMARY KEY,
    op_id bigint NOT NULL REFERENCES operations (op_id) ON DELETE CASCADE,
    kind text NOT NULL, -- shipment|correction|return
    source_doc_id bigint NOT NULL REFERENCES documents (doc_id),
    net numeric(18, 2) NOT NULL,
    vat numeric(18, 2) NOT NULL,
    vat_rate numeric(5, 2),
    recognition_date date NOT NULL,
    rule_id text NOT NULL,
    UNIQUE (op_id, kind, source_doc_id)
);

-- Паспорт каждого запуска: воспроизводимость и разбор полётов
CREATE TABLE IF NOT EXISTS runs (
    run_id uuid PRIMARY KEY,
    created_at timestamptz NOT NULL DEFAULT now(),
    question text NOT NULL,
    plan_hash text NOT NULL,
    data_version text NOT NULL,
    mode text NOT NULL,
    passport jsonb NOT NULL
);
