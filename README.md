# TextSQL

Open-source стек для Text-to-SQL:
- FastAPI для orchestration API
- vLLM/OpenAI-compatible endpoint для генерации SQL
- гибридный retrieval по схеме (Qdrant + Meilisearch + reranker)
- SQLGuard на `sqlglot` для ограничений безопасности
- исполнение SQL в `greenplum` (через Postgres-совместимый драйвер, `duckdb` доступен как fallback)

Проект ориентирован на сценарий:
1. пользователь задает вопрос на естественном языке;
2. сервис подбирает релевантные таблицы/колонки;
3. LLM генерирует SQL с учетом контекста;
4. guard проверяет и переписывает запрос (например, добавляет `LIMIT`);
5. запрос исполняется (или возвращается только rewritten SQL в `dry_run`).

## Что в репозитории

```text
apps/
  api/                 # FastAPI сервис (контекст, генерация SQL, исполнение)
  worker/              # индексация schema JSONL в Qdrant/Meili
configs/               # YAML-конфиги (частично зарезервированы на будущее)
datasets/
  schema_demo/         # демо-описание схемы в DDL (schema.sql)
  evals/               # пример eval-набора
infra/
  docker-compose.yaml  # локальный запуск сервисов
  .env.example         # пример переменных окружения
```

## Архитектура

```mermaid
flowchart LR
  U["User question"] --> A["POST /v1/prepare-context"]
  A --> R1["Qdrant (vector search)"]
  A --> R2["Meilisearch (BM25)"]
  R1 --> RR["Cross-encoder reranker"]
  R2 --> RR
  RR --> C["Context (tables/columns)"]
  C --> G["POST /v1/generate-sql"]
  G --> L["LLM (vLLM/OpenAI API)"]
  L --> S["SQL (raw)"]
  S --> E["POST /v1/execute"]
  E --> SG["SqlGuard (SELECT-only, allowlist schemas, LIMIT)"]
  SG --> DB["Greenplum (default) / DuckDB"]
```

## Предварительные требования

- Docker + Docker Compose
- (опционально) Python 3.11+, если хотите запускать API/worker без Docker

## Быстрый старт (Docker)

1. Подготовьте env-файл:
```bash
cp infra/.env.example infra/.env
```

2. Поднимите инфраструктуру и проиндексируйте демо-схему:
```bash
make up
```

Команда:
- поднимет `qdrant`, `meilisearch`, `greenplum`, `api` (LLM берется с хоста по `localhost`);
- запустит `worker`, который загрузит `datasets/schema_demo/schema.sql` в индексы.
- создаст демо-таблицы `dm_clients` и `dm_segments` в Greenplum (`infra/greenplum/init/001_schema.sql`).

Перед `make up` убедитесь, что ваш локальный LLaMA OpenAI-compatible endpoint запущен на `http://localhost:8000/v1`.

3. Проверьте API единым запросом (`/v1/ask`):
```bash
curl -sS -X POST http://localhost:8080/v1/ask \
  -H 'Content-Type: application/json' \
  -d '{
    "question":"сколько клиентов в сегменте gold за октябрь?",
    "dry_run": false,
    "preview_limit": 10
  }' | jq
```

## Как пользоваться инструментом (один текст на вход)

Теперь есть единый endpoint `POST /v1/ask`:
- на вход: только `question` (опционально `dry_run`, `preview_limit`);
- внутри автоматически выполняются этапы `intent -> retrieval -> sql_generation -> guard -> execution`;
- на выходе: финальный результат и массив `stages` со всеми промежуточными этапами.

1. Убедитесь, что сервисы подняты и схема проиндексирована:
```bash
make up
```

2. Отправьте один текстовый вопрос:
```bash
curl -sS -X POST http://localhost:8080/v1/ask \
  -H 'Content-Type: application/json' \
  -d '{
    "question": "сколько клиентов в сегменте gold за октябрь?",
    "dry_run": false,
    "preview_limit": 10
  }' | jq
```

3. Что вы получите в ответе:
- `ok`: общий статус пайплайна;
- `stages`: список всех этапов с `status`, `duration_ms`, `output` (или `error`);
- `final`: итоговые поля (`sql_raw`, `sql_rewritten`, `result_preview`, `rows_count`).

Пример (сокращенно):
```json
{
  "ok": true,
  "stages": [
    {"name":"intent","status":"ok","output":{"intent":"aggregation"}},
    {"name":"retrieval","status":"ok","output":{"tables_found":1,"columns_found":2}},
    {"name":"sql_generation","status":"ok","output":{"sql_raw":"SELECT ..."}},
    {"name":"guard","status":"ok","output":{"sql_rewritten":"SELECT ... LIMIT 1000"}},
    {"name":"execution","status":"ok","output":{"executed":true,"rows_count":1,"result_preview":[{"count":123}]}}
  ],
  "final": {
    "sql_rewritten": "SELECT ... LIMIT 1000",
    "rows_count": 1,
    "result_preview": [{"count":123}]
  }
}
```

Что важно в ежедневной работе:
- после изменения DDL-файла всегда запускайте `make index`;
- если используете локальную LLaMA, держите endpoint на `http://localhost:8000/v1`;
- для безопасной проверки можно поставить `dry_run: true` (этапы и SQL будут видны, выполнение в БД не произойдет).

## Полезные Make-команды

```bash
make up      # поднять всё + прогнать worker индексации
make index   # отдельно переиндексировать схему
make logs    # смотреть логи docker compose
make down    # остановить и удалить volume
```

## Запуск без Docker (локально)

1. Установите зависимости:
```bash
python -m pip install -e .
```

2. Поднимите внешние сервисы (минимум `qdrant`, `meilisearch`, LLM endpoint).

3. Укажите переменные окружения (см. `infra/.env.example`).

4. Постройте индексы:
```bash
python -m apps.worker.build_index --ddl datasets/schema_demo/schema.sql
```

5. Запустите API:
```bash
python -m apps.api.main
```

## Переменные окружения

Минимальный набор:

```env
APP_PORT=8080

LLM_BASE_URL=http://localhost:8000/v1
LLM_API_KEY=dummy-key
LLM_MODEL=meta-llama/Meta-Llama-3.1-8B-Instruct
LLM_TIMEOUT_SEC=120

QDRANT_URL=http://qdrant:6333
QDRANT_TIMEOUT_SEC=120
QDRANT_UPSERT_BATCH_SIZE=512
MEILI_URL=http://meilisearch:7700
MEILI_MASTER_KEY=meili_dev_key

EXECUTION_DIALECT=postgres # postgres | duckdb
PG_DSN=postgresql://gpadmin:readonly@greenplum:5432/dwh
```

Пояснения:
- `LLM_BASE_URL`: адрес локального LLaMA endpoint на хосте (`localhost`). Если API запущен в Docker, `localhost` автоматически маршрутизируется в `host.docker.internal`.
- `LLM_TIMEOUT_SEC`: timeout вызова LLM в секундах.
- `EXECUTION_DIALECT=postgres`: выполнение в Greenplum/Postgres-совместимом хранилище, требуется валидный `PG_DSN`
- `EXECUTION_DIALECT=duckdb`: выполнение в in-memory DuckDB (fallback-режим)
- `QDRANT_TIMEOUT_SEC`: HTTP timeout для запросов к Qdrant (секунды)
- `QDRANT_UPSERT_BATCH_SIZE`: размер батча при загрузке векторов в Qdrant

## API

### 1) `POST /v1/prepare-context`

Назначение: извлечь intent и кандидатов по схеме из retrieval.

Пример запроса:
```json
{
  "question": "сколько клиентов в сегменте gold за октябрь?"
}
```

Пример ответа:
```json
{
  "intent": "aggregation",
  "candidates": {
    "tables": [{"name":"dm_clients","score":0.9}],
    "columns": [{"table":"dm_clients","column":"segment_cd","score":0.85}],
    "joins": []
  }
}
```

### 2) `POST /v1/generate-sql`

Назначение: передать вопрос + контекст в LLM и получить SQL.

Пример запроса:
```json
{
  "question": "сколько клиентов в сегменте gold за октябрь?",
  "context": {
    "tables": [{"name":"dm_clients","score":0.9}],
    "columns": [
      {"table":"dm_clients","column":"segment_cd","score":0.85},
      {"table":"dm_clients","column":"created_dt","score":0.85}
    ],
    "joins": []
  }
}
```

Пример ответа:
```json
{
  "sql_raw": "SELECT COUNT(*) FROM dm_clients WHERE segment_cd = 'gold' LIMIT 1000"
}
```

### 3) `POST /v1/execute`

Назначение: проверить SQL через guard и (опционально) выполнить.

Пример запроса:
```json
{
  "sql": "SELECT * FROM dm_clients",
  "dry_run": true
}
```

Пример ответа:
```json
{
  "sql_rewritten": "SELECT * FROM dm_clients LIMIT 1000",
  "safety": {"limit_enforced": true, "schemas": ["ADS", "DM", "ODS"]},
  "result_preview": []
}
```

### 4) `POST /v1/ask`

Назначение: полный пайплайн одним запросом.

Что делает внутри:
- определяет intent;
- подбирает таблицы/колонки (retrieval);
- генерирует SQL в LLM;
- валидирует/переписывает SQL через guard;
- выполняет SQL (если `dry_run=false`).

Пример запроса:
```json
{
  "question": "сколько клиентов в сегменте gold за октябрь?",
  "dry_run": false,
  "preview_limit": 10
}
```

Пример ответа (сокращенно):
```json
{
  "ok": true,
  "stages": [
    {"name":"intent","status":"ok"},
    {"name":"retrieval","status":"ok"},
    {"name":"sql_generation","status":"ok"},
    {"name":"guard","status":"ok"},
    {"name":"execution","status":"ok"}
  ],
  "final": {
    "sql_rewritten": "SELECT ... LIMIT 1000",
    "rows_count": 1,
    "result_preview": [{"count":123}]
  }
}
```

## Как устроен retrieval

`HybridRetriever` объединяет 3 шага:

1. Vector search в Qdrant (`BAAI/bge-m3`)  
2. BM25 search в Meilisearch  
3. Rerank через cross-encoder (`BAAI/bge-reranker-large`)

Далее ранжированные строки приводятся к структуре:
- `tables`: top таблицы
- `columns`: top колонки
- `joins`: пока пустой список (placeholder)

## Формат данных для индексации

Worker ожидает один DDL-файл:
- `schema.sql` с `CREATE TABLE ...`
- опционально `COMMENT ON TABLE ...` и `COMMENT ON COLUMN ...` для описаний

Пример `schema.sql`:
```sql
CREATE TABLE dm_clients (
    client_id UUID PRIMARY KEY,
    segment_cd TEXT NOT NULL,
    created_dt DATE NOT NULL
);

COMMENT ON TABLE dm_clients IS 'Клиенты, базовые атрибуты';
COMMENT ON COLUMN dm_clients.segment_cd IS 'код сегмента';
```

Переиндексация:
```bash
python -m apps.worker.build_index --ddl datasets/schema_demo/schema.sql
```

## Безопасность и ограничения

`SqlGuard` в текущей реализации:
- запрещает multi-statement (`;`)
- разрешает только `SELECT`
- блокирует denylist ключевые слова (`INSERT`, `UPDATE`, `DELETE`, `DROP`, `TRUNCATE`, `COPY`)
- проверяет schema allowlist
- добавляет `LIMIT`, если его нет

Важно:
- в `apps/api/routers/execute.py` allowlist схем зашит как `["ads","dm","ods"]`;
- YAML `configs/guard.yaml` сейчас не подключается runtime-кодом;
- `require_time_filter` из YAML пока не применяется.

## Переключение на реальную БД

1. Загрузите свою схему в единый DDL-файл (например, `datasets/schema_demo/schema.sql`)  
2. Выполните `make index`  
3. В `infra/.env` установите:
```env
EXECUTION_DIALECT=postgres
PG_DSN=postgresql://user:password@host:5432/database
```
4. Перезапустите сервисы:
```bash
make down
make up
```

## Troubleshooting

### API не может подключиться к локальной LLaMA
- проверьте, что endpoint доступен с хоста: `curl http://localhost:8000/v1/models`;
- проверьте `LLM_BASE_URL` в `infra/.env` (обычно `http://localhost:8000/v1`);
- если в `/v1/ask` ошибка этапа `sql_generation`, используйте сообщение `base_url=...` из ответа как фактический адрес, куда API реально стучится;
- проверьте доступность LLM из контейнера API:
```bash
docker compose -f infra/docker-compose.yaml --env-file infra/.env exec api \
  python -c "import os,urllib.request;print(urllib.request.urlopen(os.getenv('LLM_BASE_URL').replace('localhost','host.docker.internal')+'/models', timeout=5).status)"
```
- если хотите использовать встроенный контейнерный vLLM вместо локальной LLaMA, запустите compose с профилем:
```bash
docker compose -f infra/docker-compose.yaml --env-file infra/.env --profile local-vllm up -d --build
```

### Пустой контекст в `/prepare-context`
- проверьте, что worker успешно выполнил индексацию;
- проверьте доступность `QDRANT_URL` и `MEILI_URL`;
- запустите `make index` повторно.

### Таймаут при индексации в Qdrant (`WriteTimeout`)
- уменьшите `QDRANT_UPSERT_BATCH_SIZE` (например, `256`);
- увеличьте `QDRANT_TIMEOUT_SEC` (например, `180` или `300`);
- повторите `make index`.

### Ошибка `Unsupported EXECUTION_DIALECT`
- допустимы только `duckdb` или `postgres`;
- для `postgres` обязателен `PG_DSN`.

## Текущее состояние и roadmap

В коде уже реализованы базовые блоки end-to-end pipeline, но часть конфигов и моделей пока placeholders:
- `apps/worker/seed_demo_schema.py` — заготовка под extraction схемы из реальной БД;
- `apps/api/core/models.py` — заготовка под Pydantic-модели;
- `configs/*.yaml` частично не подключены к runtime.

Это нормальная база для дальнейшего усиления:
- строгие request/response модели;
- richer planner (джойны, фильтры по времени, бизнес-правила);
- метрики качества на eval-наборе;
- подключение guard/retrieval-настроек из YAML.
