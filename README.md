# AT-ONTOLOGY

Базовый сервис управления онтологиями и моделями онтологий: Django + `adrf` +
`at_queue`, аутентификация через `AT_USER_NG` (`AuthWorker`), а также Django
admin.

## Возможности

- REST API (`/api/`) с полным CRUD:
  - модели онтологий и их составляющие: `ontology-models`, `data-types`, `constraints`,
    `vertex-types`, `relationship-types`, `vertex-type-properties`,
    `relationship-type-properties`, `vertex-type-artifacts`,
    `relationship-type-artifacts`;
  - онтологии и их составляющие: `ontologies`, `vertices`, `relationships`,
    `vertex-properties`, `vertex-artifacts`, `relationship-properties`,
    `relationship-artifacts`;
- импорт модели онтологии и онтологии из `.yaml/.yml` и архивов (zip/tar) с
  помощью `at-ontology-parser`: `POST /api/ontology-models/import/` (только
  суперпользователь) и `POST /api/ontologies/import/` (открытая — всем, личная —
  с токеном); при конфликте имени или ошибке импорта изменения не сохраняются;
- экспорт: `GET /api/ontology-models/{id}/export/` и
  `GET /api/ontologies/{id}/export/` — YAML (без артефактов) или zip-архив с YAML
  и артефактами;
- `GET /api/me/` — информация о текущем пользователе (по токену);
- Swagger/Redoc: `/api/swagger/`, `/api/redoc/`, схема `/api/schema/`;
- Django admin: `/admin/`.

Права:
- чтение моделей онтологий и их составляющих — всем; изменение — только
  суперпользователю (по данным `AT_USER_NG`);
- онтологии: открытые (`user_id IS NULL`) читаются и изменяются всеми, личные —
  только владельцем; запись дочерних ресурсов наследует права онтологии;
- импорт модели — только суперпользователь; импорт онтологии — открытая без
  токена, личная — с токеном;
- конфликт имени или ошибка валидации → 400 без изменений; удаление при
  ссылках (`ProtectedError`, импорт модели онтологией/моделью) → 409.

## Требования

- Python 3.12, Poetry
- RabbitMQ и запущенный `at_queue`
- `AT_USER_NG` (`AuthWorker`) для проверки токенов
- PostgreSQL (production) или SQLite (локальная разработка)

## Переменные окружения

Список и значения по умолчанию — в `.env.sample`. Основные группы:

- `RABBITMQ_*`, `DB_ENGINE`, `DB_NAME`, `DB_USER`, `DB_PASS`, `DB_HOST`, `DB_PORT`;
- `AT_ONTOLOGY_HOST`, `AT_ONTOLOGY_PORT` — адрес HTTP-сервера;
- `SECRET_KEY`, `DEBUG`, `ALLOWED_HOSTS`, `CORS_ALLOW_ALL_ORIGINS`, `CORS_ALLOWED_ORIGINS`;
- `DJANGO_SUPERUSER_*` — создание суперпользователя Django при старте.

## Запуск и проверка

```bash
poetry install
cp .env.sample .env
poetry run python -m at_ontology          # миграции, стандартные модели, uvicorn + at_queue
poetry run python manage.py test at_ontology.apps.ontology_api -v 2
poetry run python manage.py test at_ontology.apps.ontology_model.tests at_ontology.apps.ontology.tests.test_load_legacy -v 1
poetry build
```

При старте после миграций загружаются отсутствующие стандартные модели
онтологий (`at_ontology.model_definitions.load_standard_models_if_missing()`).
