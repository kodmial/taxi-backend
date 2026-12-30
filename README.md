# taxi-backend

Серверная часть (REST API) для клиентского приложения `taxi-android-client` и приложения водителя `taxi-android-driver`.

Сервер на Python FastAPI. Данные хранятся в файловой базе SQLite через SQLAlchemy 2.0; схема создаётся при запуске приложения (lifespan).

## Стек

- Python 3.9+
- FastAPI (Pydantic v2)
- SQLAlchemy 2.0
- SQLite
- Uvicorn

## База данных

По умолчанию используется файл `data/taxi.db` (`sqlite:///data/taxi.db`). Каталог `data/` создаётся автоматически и не отслеживается в git.

URL подключения выбирается в порядке `TAXI_DATABASE_URL` → `DATABASE_URL` → `sqlite:///data/taxi.db`. Для SQLite на каждом соединении включаются `WAL`, `foreign_keys=ON` и `busy_timeout=5000`.

## Запуск

Установить зависимости (один раз):

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

Запустить сервер одной командой:

```bash
./scripts/run.sh
```

Скрипт создаёт `data/`, поднимает `uvicorn app.main:app` на `0.0.0.0:8000` и использует `TAXI_DATABASE_URL` или `DATABASE_URL`, если они заданы; иначе — `sqlite:///data/taxi.db`. Дополнительные аргументы передаются в `uvicorn`.

Сервер доступен по адресу `http://127.0.0.1:8000`. Интерактивная документация — `/docs` (Swagger UI) и `/redoc`.

Пример запуска с другой базой:

```bash
TAXI_DATABASE_URL=sqlite:///tmp/taxi-test.db ./scripts/run.sh
```

## API

| Метод | Путь | Описание |
|---|---|---|
| `GET` | `/health` | Проверка доступности сервиса и БД: `{"status": "ok", "database": "ok"}` |
| `POST` | `/api/v1/clients/register` | Зарегистрировать клиента |
| `GET` | `/api/v1/clients/{client_id}` | Получить клиента по UUID |
| `POST` | `/api/v1/drivers/register` | Зарегистрировать водителя |
| `GET` | `/api/v1/drivers` | Список водителей; query-параметр `status` |
| `GET` | `/api/v1/drivers/{driver_id}` | Получить водителя по UUID |
| `PATCH` | `/api/v1/drivers/{driver_id}/status` | Изменить статус водителя (`offline`, `online`, `busy`) |
| `POST` | `/api/v1/rides` | Создать заказ поездки |
| `GET` | `/api/v1/rides` | Список заказов; query-параметры `status`, `client_id`, `driver_id`, `limit` (1..100, по умолчанию 50) |
| `GET` | `/api/v1/rides/{ride_id}` | Получить заказ по UUID |
| `POST` | `/api/v1/rides/{ride_id}/accept` | Атомарно принять `pending`-заказ водителем (`{"driver_id": ...}`) |
| `POST` | `/api/v1/rides/{ride_id}/arrive` | Водитель прибыл на место подачи |
| `POST` | `/api/v1/rides/{ride_id}/start` | Начать поездку |
| `POST` | `/api/v1/rides/{ride_id}/complete` | Завершить поездку |
| `POST` | `/api/v1/rides/{ride_id}/cancel` | Отменить поездку клиентом или назначенным водителем |

### Примеры

Зарегистрировать клиента и сохранить возвращённый `id` (UUID):

```bash
CLIENT_ID=$(curl -s -X POST http://127.0.0.1:8000/api/v1/clients/register \
  -H 'Content-Type: application/json' \
  -d '{"name": "Анна", "phone": "+79991112233"}' \
  | python3 -c 'import json, sys; print(json.load(sys.stdin)["id"])')
```

Зарегистрировать водителя и создать заказ:

```bash
curl -X POST http://127.0.0.1:8000/api/v1/drivers/register \
  -H 'Content-Type: application/json' \
  -d '{"name": "Иван", "phone": "+79990000000", "car": "Lada Vesta"}'

curl -X POST http://127.0.0.1:8000/api/v1/rides \
  -H 'Content-Type: application/json' \
  -d "{
    \"client_id\": \"${CLIENT_ID}\",
    \"pickup_address\": \"ул. Ленина, 1\",
    \"destination_address\": \"Аэропорт\"
  }"
```

Полный цикл заказа: `accept` → `arrive` → `start` → `complete` (в теле запроса передаётся `{"driver_id": "<uuid>"}`). Закрытые статусы — `completed` и `cancelled`.

## Тесты

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements-dev.txt
pytest
```

Одна команда запускает все тесты, включая сквозной e2e-тест (`tests/test_e2e.py`). E2E-тест сам поднимает сервер на временной SQLite-базе и проходит цикл `/health` → регистрация клиента → регистрация водителя → поездка → `accept` → `arrive` → `start` → `complete`; вручную запускать сервер не нужно.

## Структура

```
.
├── requirements.txt
├── requirements-dev.txt
├── pytest.ini
├── .gitignore
├── README.md
├── scripts
│   └── run.sh
├── tests
│   ├── conftest.py
│   ├── test_api.py
│   ├── test_accept.py
│   ├── test_db.py
│   ├── test_e2e.py
│   ├── test_lifecycle.py
│   ├── test_registration.py
│   └── test_rides.py
└── app
    ├── __init__.py
    ├── config.py
    ├── db.py
    ├── main.py
    ├── models.py
    └── services
        ├── __init__.py
        └── rides.py
```

- `scripts/run.sh` — запуск сервера одной командой.
- `app/main.py` — FastAPI-приложение и эндпоинты.
- `app/config.py` — выбор URL базы данных из окружения.
- `app/db.py` — SQLAlchemy 2.0 модели, подключение, PRAGMA и создание схемы.
- `app/models.py` — Pydantic-схемы и операции с клиентами и водителями.
- `app/services/rides.py` — доменные операции жизненного цикла поездок.
