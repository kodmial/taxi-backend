# taxi-backend

Серверная часть (REST API) для клиентского приложения `taxi-android-client` и приложения водителя `taxi-android-driver`.

Скелет на Python FastAPI. Данные хранятся в памяти процесса (словари), поэтому после перезапуска сервера заказы и водители сбрасываются.

## Стек

- Python 3.9+
- FastAPI (Pydantic v2)
- Uvicorn

## Запуск

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
uvicorn app.main:app --reload
```

Сервер поднимется на `http://127.0.0.1:8000`. Интерактивная документация — `/docs` (Swagger UI) и `/redoc`.

## API

| Метод | Путь | Описание |
|---|---|---|
| `GET` | `/health` | Проверка доступности сервиса: `{"status": "ok"}` |
| `POST` | `/api/v1/rides` | Создать заказ поездки |
| `GET` | `/api/v1/rides` | Список заказов; query-параметры `status`, `limit` (1..100, по умолчанию 50) |
| `GET` | `/api/v1/rides/{ride_id}` | Получить заказ по UUID |
| `POST` | `/api/v1/drivers` | Зарегистрировать водителя |
| `GET` | `/api/v1/drivers` | Список водителей; query-параметр `status` |
| `GET` | `/api/v1/drivers/{driver_id}` | Получить водителя по UUID |
| `PATCH` | `/api/v1/drivers/{driver_id}/status` | Изменить статус водителя (`offline`, `online`, `busy`) |

### Примеры

Создать заказ:

```bash
curl -X POST http://127.0.0.1:8000/api/v1/rides \
  -H 'Content-Type: application/json' \
  -d '{
    "client_id": "client-1",
    "pickup_address": "ул. Ленина, 1",
    "destination_address": "Аэропорт"
  }'
```

Получить список заказов:

```bash
curl http://127.0.0.1:8000/api/v1/rides
```

Создать водителя и вывести его на линию:

```bash
curl -X POST http://127.0.0.1:8000/api/v1/drivers \
  -H 'Content-Type: application/json' \
  -d '{"name": "Иван", "phone": "+79990000000", "car": "Lada Vesta"}'

curl -X PATCH http://127.0.0.1:8000/api/v1/drivers/<driver_id>/status \
  -H 'Content-Type: application/json' \
  -d '{"status": "online"}'
```

## Тесты

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements-dev.txt
pytest
```

## Структура

```
.
├── requirements.txt
├── requirements-dev.txt
├── pytest.ini
├── .gitignore
├── tests
│   ├── conftest.py
│   └── test_api.py
└── app
    ├── __init__.py
    └── main.py
```

- `app/main.py` — FastAPI-приложение, Pydantic-модели, in-memory хранилище и эндпоинты.
