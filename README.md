# Anime Radar — Scheduled Release Pipeline & Telegram Bot

[![Python](https://img.shields.io/badge/Python-3.12%20%7C%203.14-blue?logo=python)](https://python.org)
[![PostgreSQL](https://img.shields.io/badge/PostgreSQL-Neon.tech-green?logo=postgresql)](https://neon.tech)
[![Telegram](https://img.shields.io/badge/Telegram-Bot%20API-blue?logo=telegram)](https://telegram.org)
[![Sentry](https://img.shields.io/badge/Observability-Sentry.io-purple?logo=sentry)](https://sentry.io)
[![License](https://img.shields.io/badge/License-MIT-yellow)](LICENSE)

Пайплайн по расписанию (GitHub Actions, каждый час) и Telegram-бот на вебхуках для персонального отслеживания выхода новых серий аниме: подписки на тайтлы, рейтинги, таймеры релизов и дедупликация уведомлений на уровне БД.

---

## Архитектура системы

```mermaid
flowchart TD
    subgraph Data Sources
        AL[AniList GraphQL API\nPublic rate-limited API]
    end

    subgraph Core Pipeline Engine
        Cron[GitHub Actions Cron / Worker] --> Ingest[State Diffing & Ingestion Engine]
        AL --> Ingest
        
        Ingest --> Deduplicate{Серия уже отправлялась?}
        Deduplicate -->|Нет| Dispatch[Personalized Dispatcher]
        Deduplicate -->|Да| Skip[Idempotent Skip]
        
        Dispatch --> TG[Telegram Notification with Poster & Buttons]
    end

    subgraph Storage Layer
        Dispatch --> Neon[(Neon Serverless PostgreSQL\nCatalog, Subscriptions & Deduplication Log)]
        Neon -.-> Deduplicate
    end

    subgraph Observability
        Ingest -.-> Sentry[Sentry.io Error Tracking]
        Dispatch -.-> Sentry
    end
```

---

## Ключевые возможности

1. **GraphQL Ingestion:** Выгрузка комплексных структур данных (метаданные, таймстемпы, HD-постеры `extraLarge`, студии, жанры и оценки) за единый сетевой запрос.
2. **Строгие контракты данных (Data Contracts):** Типизированные модели и валидация ответов AniList на базе **Pydantic v2**.
3. **Идемпотентность и защита от дублей:** Контроль уникальности серий на уровне СУБД (`CONSTRAINT unique_anime_episode UNIQUE (anime_id, episode_number)`).
4. **Data Retention Policy:** Автоматическая очистка записей серий старше 90 дней ограничивает рост журнала `processed_episodes`.
5. **Интерактивный Telegram-бот (`aiogram`):**
   * Быстрый поиск аниме по тексту или команде `/track` на русском и английском языках.
   * Для русских названий сначала используются варианты полного запроса в AniList, затем бесплатные Wikimedia и Shikimori для поиска оригинального названия.
   * Персональный список подписок (`/list`) с inline-кнопками удаления и статусами (`Онгоинг` / `Завершено`).
   * Ручная проверка релизов прямо из меню бота.
6. **Smart Retention & «Радар эфира» (Live Airing Match):**
   * Автоматический подбор свежих серий по любимым жанрам для пользователей, у которых все тайтлы в коллекции завершены.
   * Доставка без звука (`disable_notification=True`) и строгая воронка TOP-1 с кулдауном 24 часа.
   * Интерактивная кнопка «Добавить в отслеживание» в 1 клик.
7. **Интерактивный рекомендательный движок («Что посмотреть?»):**
   * Персональные рекомендации популярных онгоингов на основе коллекции пользователя или мирового рейтинга AniList.
8. **Production Observability:** Централизованный сбор ошибок и контекста через **Sentry** с маскированием чувствительных данных.

---

## Стек технологий

* **Язык:** Python 3.12+ / 3.14
* **Сетевой клиент:** `httpx` (async)
* **Каталоги:** AniList GraphQL + Wikimedia/Shikimori (русский поиск, без API-ключей)
* **Telegram Framework:** `aiogram 3.x`
* **Валидация:** `pydantic v2`
* **База данных:** `asyncpg` + Neon PostgreSQL (Serverless Scale-to-Zero)
* **Observability:** `sentry-sdk`
* **CI/CD & Оркестрация:** GitHub Actions (Cron каждый час)
* **Cloud Webhook Hosting:** Vercel Serverless (24/7 Webhook Engine)

---

## Локальный запуск

1. **Клонируйте репозиторий:**
   ```bash
   git clone https://github.com/K0ldan/anime-radar-test.git
   cd anime-radar-test
   ```

2. **Создайте и активируйте виртуальное окружение:**
   ```bash
   python -m venv venv
   # Windows:
   .\venv\Scripts\activate
   # Linux/macOS:
   source venv/bin/activate
   ```

3. **Установите зависимости:**
   ```bash
   pip install -r requirements.txt
   ```

4. **Настройте переменные окружения:**
   Скопируйте пример конфига:
   ```bash
   cp .env.example .env
   ```
   Заполните ваши ключи в `.env`:
   ```env
   TELEGRAM_BOT_TOKEN=...
   TELEGRAM_CHAT_ID=...
   NEON_DATABASE_URL=postgresql://...
   SENTRY_DSN=https://...
   ```
   `SENTRY_DSN` необязателен. `TELEGRAM_CHAT_ID` нужен только для общих карточек администратору, когда у пользователей ещё нет подписок.

5. **Запустите пайплайн проверки:**
   ```bash
   python main.py
   ```

6. **Запустите интерактивного бота:**
   ```bash
   python -m src.bot
   ```

---

## Безопасность webhook

Telegram POST-запросы принимаются только с правильным Secret Token, а размер тела ограничен 1 МБ. Публичный GET `/` является только проверкой доступности и не обращается к БД или Telegram.

Повторная установка webhook по умолчанию отключена и не влияет на уже настроенный webhook. Для разовой настройки задайте в Vercel `WEBHOOK_SETUP_KEY` (случайная строка длиной не менее 32 символов) и HTTPS-адрес `PUBLIC_WEBHOOK_URL`, затем передайте ключ в заголовке `X-Webhook-Setup-Key`. После настройки ключ можно удалить из окружения.

---

## Лицензия

Проект распространяется под открытой лицензией [MIT](LICENSE).
