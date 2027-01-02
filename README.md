# AT-ONTOLOGY

Базовый сервис управления онтологиями и моделями онтологий: Django + `adrf` +
`at_queue`, аутентификация через `AT_USER_NG` (`AuthWorker`), Django admin и
REST API. Веб-интерфейс — отдельный проект `AT_ONTOLOGY_FRONT`.

## Возможности

- REST API (`/api/`) с полным CRUD ресурсов:
  - модели онтологий и их составляющие: `ontology-models`, `data-types`,
    `constraints`, `vertex-types`, `relationship-types`,
    `vertex-type-properties`, `relationship-type-properties`,
    `vertex-type-artifacts`, `relationship-type-artifacts`;
  - онтологии и их составляющие: `ontologies`, `vertices`, `relationships`,
    `vertex-properties`, `vertex-artifacts`, `relationship-properties`,
    `relationship-artifacts`.
- Списки поддерживают поиск `?search=` и фильтры по UUID родительских
  сущностей (`?ontology_model=`, `?ontology=`, `?vertex_type=`,
  `?relationship_type=`, `?vertex=`, `?relationship=`, `?definition=` и т. п.);
  для онтологий — `?scope=public|personal`, для моделей — `?imports=<uuid>`
  (модели, импортирующие указанную модель). Фильтр `imports` множественный:
  поддерживаются повторяющийся параметр (`?imports=<uuid1>&imports=<uuid2>`) и
  перечисление через запятую; возвращаются модели, импортирующие любую из
  указанных (без дублей). Невалидный UUID в фильтре → `400`.
  Для `data-types`, `vertex-types`, `relationship-types`:
  - `?ontology=<uuid>` — сущности всех моделей семейства импортов онтологии
    (транзитивно); несуществующая/недоступная онтология → `404`;
  - `?ontology_model=<uuid>&include_imports=true` — сущности модели и её
    транзитивных импортов (без `ontology_model` или при некорректном значении
    `include_imports` → `400`).
  Импорты моделей направленные: `OntologyModel.imports` содержит только
  импортируемые модели (`symmetrical=False`).
  Для связей `?search=` дополнительно ищет по именам/названиям исходной и целевой
  вершин (`source__name/label`, `target__name/label`); ответ списка связей
  содержит read-only поля `source_name`, `source_label`, `target_name`,
  `target_label`.
- Все списочные эндпоинты (`GET /api/<resource>/`) постраничны: параметры
  `?page=` (с 1) и `?page_size=` (по умолчанию 50, максимум 1000), ответ —
  `{"count", "next", "previous", "results"}`; невалидная/несуществующая
  страница → `404`; порядок сортировки детерминирован. Детальные эндпоинты,
  `GET /api/me/`, `import`/`export`/`delete-by-type` контракт не меняют.
- `GET /api/me/` — информация о текущем пользователе (`id`, `username`,
  `is_superuser`); без токена возвращает анонимные пустые значения.
- Swagger/Redoc: `/api/swagger/`, `/api/redoc/`, OpenAPI-схема `/api/schema/`.
- Django admin: `/admin/` (сохранён).
- При старте после миграций загружаются отсутствующие стандартные модели
  онтологий (`at_ontology.model_definitions.load_standard_models_if_missing()`),
  создаётся суперпользователь Django по `DJANGO_SUPERUSER_*` (если задан).

### Импорт

- `POST /api/ontology-models/import/` — multipart-поле `file` (`.yaml/.yml`,
  zip/tar/tar.gz/tar.bz2), только суперпользователь.
- `POST /api/ontologies/import/` — multipart-поля `file` и опционально
  `is_public`: без токена доступен только импорт открытой онтологии; для
  авторизованного пользователя по умолчанию создаётся личная онтология
  (`is_public=false`), явное `is_public=true` создаёт открытую.
- Импорт выполняется через `at-ontology-parser` (`Parser` + `DBLoader`):
  - импорты вида `imports: [<model-name>]` и вложенные файлы моделей в архивах
    сопоставляются с моделями, уже существующими в БД; отсутствующая модель →
    400 без записи (автоматически модели не создаются); модели, импортируемые
    из архива, должны существовать в БД;
  - импорт из архива/файла разрешает только относительные пути внутри
    загруженного архива; абсолютные пути, выход за пределы каталога и
    символические ссылки отклоняются;
  - файлы артефактов из архива сохраняются в БД;
  - конфликт имени, ошибка парсинга/валидации/формата → 400 без изменений;
    запись в БД выполняется атомарно (включая импорты и дочерние сущности).

### Экспорт

- `GET /api/ontology-models/{id}/export/` — доступно всем (модели читаются
  всем).
- `GET /api/ontologies/{id}/export/` — по правам чтения онтологии.
- Если артефактов нет — скачивается `<name>.yaml` (импорты в виде
  `<model-name>`); если артефакты есть — `<name>.zip` с YAML и файлами
  артефактов (включая артефакты импортируемых моделей). Несогласованные
  артефакты (путь без содержимого или содержимое без пути) → 400; пустое
  содержимое артефакта поддерживается.

### Артефакты

- `GET /api/vertex-type-artifacts/{id}/download/`,
  `GET /api/relationship-type-artifacts/{id}/download/`,
  `GET /api/vertex-artifacts/{id}/download/`,
  `GET /api/relationship-artifacts/{id}/download/` — скачивание файла артефакта
  (`FileResponse`, имя из `default_path`/`path` или имени определения, MIME из
  `mime_type`); отсутствующее содержимое → `404`, недоступная личная онтология
  → `404`.
- Создание/обновление артефактов (`POST`/`PATCH`) поддерживает как JSON с
  base64-строкой (`default_content`/`content`), так и `multipart/form-data` с
  загружаемым файлом в том же поле; пустая строка очищает содержимое.

### Валидация и удаление

- Строгая доменная согласованность: типы вершин/связей и типы данных свойств
  должны принадлежать моделям, импортированным онтологией/моделью (с учётом
  транзитивных импортов); `source`/`target` связи — в той же онтологии;
  `definition` свойства/артефакта — от типа сущности; `derived_from` и
  `valid_source_types`/`valid_target_types` — из семейства моделей.
  Проверка выполняется и при `PATCH`/`PUT` (по итоговому состоянию).
- Изменение `imports` с удалением импортов выполняется каскадно и атомарно:
  - у модели удаляются отнаследованные типы (включая транзитивно зависимые
    модели), наследующие типы из моделей, переставших быть импортируемыми;
  - у онтологии удаляются вершины и связи с типами вне нового семейства
    импортов (вместе с их свойствами/артефактами и связями удаляемых вершин);
  - остальные невалидные ссылки (например, свойство использует тип данных из
    удаляемой модели) приводят к `400` и полному откату изменений.
  Перенос типа в другую модель при наличии ссылок на него запрещён (400).
- Уникальность имён проверяется до записи; конфликт → 400.
- Удаление при ссылках (`ProtectedError`, импорт модели онтологией/другой
  моделью) → 409 с пояснением, без удаления и без отцепления импортов.
- Массовое удаление связей заданного типа в онтологии:
  `DELETE /api/relationships/delete-by-type/?ontology=<uuid>&type=<uuid>` —
  доступно по правам записи онтологии; каскадно удаляет свойства и артефакты
  связей; ответ `{"ontology", "type", "deleted"}` с числом удалённых связей.
- Количество связей по типам в онтологии:
  `GET /api/relationships/type-counts/?ontology=<uuid>` —
  ответ `[{"type": "<uuid>", "count": N}]` (по убыванию `count`, затем `type`);
  отсутствующий/некорректный `ontology` → `400`, недоступная онтология → `404`.

### Права

- чтение моделей онтологий и их составляющих — всем; изменение — только
  суперпользователю (данные `is_superuser` приходят из `AT_USER_NG`);
- онтологии: открытые (`user_id IS NULL`) читаются и изменяются всеми, личные —
  только владельцем (остальным возвращается 404); запись дочерних ресурсов
  наследует права онтологии;
- импорт модели — только суперпользователь; импорт онтологии — открытая без
  токена, личная — с токеном;
- `user_id` и `is_public` в `PATCH`/`PUT` не изменяются (read-only);
- невалидный токен → 401, недоступность `AuthWorker` → 503.

## Требования

- Python 3.12, Poetry
- RabbitMQ и запущенный `at_queue`
- `AT_USER_NG` (`AuthWorker`) для проверки токенов
- PostgreSQL (production) или SQLite (локальная разработка)

## Переменные окружения и CLI

Полный пример — в `.env.sample`. Основные группы:

- RabbitMQ: `RABBIT_MQ_HOST`, `RABBIT_MQ_PORT`, `RABBIT_MQ_USER`,
  `RABBIT_MQ_PASS`, `RABBIT_MQ_VIRTUALHOST`, `RABBIT_MQ_URL` (также
  поддерживаются CLI-аргументы `--host`, `--port`, `--login`, `--password`,
  `--virtualhost`, `--url`);
- БД: `DB_ENGINE` (`sqlite`/`postgres`), `DB_NAME`, `DB_USER`, `DB_PASS`,
  `DB_HOST`, `DB_PORT` (CLI: `--db-engine`, `--db-name`, `--db-user`,
  `--db-password`, `--db-host`, `--db-port`);
- HTTP-сервер: `AT_ONTOLOGY_HOST`, `AT_ONTOLOGY_PORT` (CLI: `--server-host`,
  `--server-port`);
- Django: `SECRET_KEY`, `DEBUG`, `ALLOWED_HOSTS`, `CORS_ALLOW_ALL_ORIGINS`,
  `CORS_ALLOWED_ORIGINS`; `DJANGO_SUPERUSER_USERNAME/EMAIL/PASSWORD` — создание
  суперпользователя Django при старте.

Приоритет: CLI-аргументы > переменные окружения > `.env` > значения по
умолчанию.

## Запуск и проверка

```bash
poetry install
poetry lock           # при изменении зависимостей в pyproject.toml
cp .env.sample .env
poetry run python -m at_ontology          # миграции, стандартные модели, uvicorn + at_queue
poetry run python -m at_ontology call_command <command> [args]   # Django management-команда без запуска сервера
poetry run python -m at_ontology call_command load_ontology_model --file <path>
poetry run python manage.py test at_ontology.apps.ontology_api -v 2
poetry run python manage.py test at_ontology.apps.ontology.tests.test_load_legacy -v 1
pre-commit run --all-files
poetry build
```

Примечание: в `at_ontology.apps.ontology_model.tests` есть устаревшие
unit-тесты с пре-существующими падениями (не входят в обязательный прогон
API-тестов).

## Связанные проекты

- `AT_ONTOLOGY_FRONT` — веб-интерфейс (Vite + React + Ant Design), работает с
  API этого сервиса; развёрнут в `AT_APPLIED_ONTOLOGIES_INFRA` как
  `at_ontology_front`.
- `AT_APPLIED_ONTOLOGIES_INFRA` — Docker Compose-инфраструктура набора
  компонентов.
