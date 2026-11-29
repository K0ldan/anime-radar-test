import asyncio
import hashlib
import hmac
import json
import os
import sys
from pathlib import Path

# Добавляем корень проекта в путь поиска модулей
BASE_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BASE_DIR))

from aiogram.types import Update

from src.bot import bot, db, dp, setup_bot_commands
from src.observability import init_sentry, scrub_text

_initialized = False
_init_lock = asyncio.Lock()
MAX_WEBHOOK_BODY_SIZE = 1_048_576

# Вычисление детерминированного криптографического токена для верификации запросов от Telegram
BOT_TOKEN = os.getenv("TELEGRAM_BOT_TOKEN", "")
WEBHOOK_SECRET = (
    os.getenv("TELEGRAM_WEBHOOK_SECRET")
    or hashlib.sha256(f"ar_secret_{BOT_TOKEN}".encode()).hexdigest()[:32]
)


async def ensure_initialized() -> bool:
    """Инициализация БД и команд бота при первом холодном старте."""
    global _initialized
    if _initialized:
        return True
    async with _init_lock:
        if _initialized:
            return True
        try:
            init_sentry("telegram-bot")
            await db.init_schema()
            await setup_bot_commands()
            _initialized = True
            return True
        except Exception as e:
            print(
                f"⚠️ Ошибка инициализации сервиса: {scrub_text(str(e))}",
                file=sys.stderr,
            )
            return False


async def send_plain_response(send, status: int, body: str):
    encoded_body = body.encode()
    await send(
        {
            "type": "http.response.start",
            "status": status,
            "headers": [
                (b"content-type", b"text/plain; charset=utf-8"),
                (b"content-length", str(len(encoded_body)).encode()),
            ],
        }
    )
    await send({"type": "http.response.body", "body": encoded_body})


async def app(scope, receive, send):
    """Нативный ASGI обработчик для Vercel Serverless Functions с проверкой подписи Telegram."""
    if scope["type"] != "http":
        return

    method = scope.get("method", "GET")
    path = scope.get("path", "/")
    # Vercel rewrite подменяет path на /api/index.py, поэтому команду установки
    # вебхука определяем по query-параметру (path оставлен для обратной совместимости)
    query_string = scope.get("query_string", b"").decode("utf-8", errors="ignore")

    # === GET запросы: Health-check и привязка вебхука ===
    if method == "GET":
        if "/set_webhook" in path or "set_webhook" in query_string:
            setup_key = os.getenv("WEBHOOK_SETUP_KEY", "")
            headers = dict(scope.get("headers", []))
            provided_key = headers.get(b"x-webhook-setup-key", b"").decode(
                "utf-8", errors="ignore"
            )
            if len(setup_key) < 32 or not hmac.compare_digest(
                provided_key, setup_key
            ):
                await send_plain_response(
                    send, 403, "Forbidden: webhook setup is disabled"
                )
                return

            public_url = os.getenv("PUBLIC_WEBHOOK_URL", "").strip()
            if not public_url.startswith("https://"):
                await send_plain_response(
                    send, 503, "Webhook setup is not configured"
                )
                return
            webhook_url = public_url.rstrip("/") + "/"

            try:
                if not await ensure_initialized():
                    await send_plain_response(
                        send, 503, "Service initialization temporarily unavailable"
                    )
                    return

                await bot.set_webhook(
                    url=webhook_url,
                    secret_token=WEBHOOK_SECRET,
                    drop_pending_updates=True,
                    allowed_updates=["message", "callback_query"],
                )
                info = await bot.get_webhook_info()

                body = json.dumps(
                    {
                        "status": "success",
                        "message": f"Webhook успешно защищен и установлен на {webhook_url}",
                        "webhook_info": {
                            "url": info.url,
                            "pending_update_count": info.pending_update_count,
                            "has_custom_certificate": info.has_custom_certificate,
                        },
                    },
                    ensure_ascii=False,
                    indent=2,
                ).encode()

                await send(
                    {
                        "type": "http.response.start",
                        "status": 200,
                        "headers": [
                            (b"content-type", b"application/json; charset=utf-8"),
                            (b"content-length", str(len(body)).encode()),
                        ],
                    }
                )
                await send({"type": "http.response.body", "body": body})
            except Exception as e:
                print(
                    f"⚠️ Ошибка установки Webhook: {scrub_text(str(e))}",
                    file=sys.stderr,
                )
                await send_plain_response(
                    send, 500, "Не удалось установить Webhook. Попробуйте позже."
                )
            return

        # Главная страница (дешёвая проверка доступности без обращений к внешним сервисам)
        body = (
            b"OK - Anime Radar webhook endpoint is reachable.\n\n"
            b"POST endpoint is protected with Telegram Secret Token.\n"
        )
        await send(
            {
                "type": "http.response.start",
                "status": 200,
                "headers": [
                    (b"content-type", b"text/plain; charset=utf-8"),
                    (b"content-length", str(len(body)).encode()),
                ],
            }
        )
        await send({"type": "http.response.body", "body": body})
        return

    # === POST запросы: входящие сообщения и кнопки от Telegram ===
    if method == "POST":
        headers = dict(scope.get("headers", []))
        received_token = headers.get(b"x-telegram-bot-api-secret-token", b"").decode(
            "utf-8", errors="ignore"
        )

        # Строгая верификация: отсекаем любых спамеров или сканеров
        if not hmac.compare_digest(received_token, WEBHOOK_SECRET):
            print(
                "🛑 Отклонён неавторизованный POST-запрос: неверный Secret Token!",
                file=sys.stderr,
            )
            forbidden_body = b"Forbidden: Invalid or missing Telegram secret token"
            await send(
                {
                    "type": "http.response.start",
                    "status": 403,
                    "headers": [
                        (b"content-type", b"text/plain; charset=utf-8"),
                        (b"content-length", str(len(forbidden_body)).encode()),
                    ],
                }
            )
            await send({"type": "http.response.body", "body": forbidden_body})
            return

        body_parts = []
        body_size = 0
        more_body = True
        while more_body:
            message = await receive()
            chunk = message.get("body", b"")
            body_size += len(chunk)
            if body_size > MAX_WEBHOOK_BODY_SIZE:
                await send_plain_response(
                    send, 413, "Webhook request body is too large"
                )
                return
            body_parts.append(chunk)
            more_body = message.get("more_body", False)

        full_body = b"".join(body_parts)

        if not await ensure_initialized():
            await send_plain_response(
                send, 503, "Service initialization temporarily unavailable"
            )
            return

        try:
            update_data = json.loads(full_body.decode("utf-8"))
            update = Update.model_validate(update_data, context={"bot": bot})
            await dp.feed_update(bot=bot, update=update)
        except Exception as e:
            print(
                f"⚠️ Ошибка обработки входящего обновления: {scrub_text(str(e))}",
                file=sys.stderr,
            )
            await send_plain_response(
                send, 500, "Не удалось обработать обновление. Попробуйте позже."
            )
            return

        resp_body = b"OK"
        await send(
            {
                "type": "http.response.start",
                "status": 200,
                "headers": [
                    (b"content-type", b"text/plain"),
                    (b"content-length", str(len(resp_body)).encode()),
                ],
            }
        )
        await send({"type": "http.response.body", "body": resp_body})
