# Autonomous OpenAI Web Agent (Prototype)

Универсальный автономный веб-агент (Playwright + OpenAI) — **без** преднаписанных шагов или селекторов.
Агент предоставляет только инструменты (click/type/navigate/extract_text/screenshot) — LLM решает, что делать.

## Установка
```
python -m venv .venv
source .venv/bin/activate  # Windows: .venv\Scripts\activate
pip install -r requirements.txt
playwright install
```

## Настройка
Скопируйте `.env.example` в `.env` и заполните `OPENAI_API_KEY`.

## Запуск
1. Запустить веб-сервер (он автоматически запустит агента):
   ```
   python -m agent.web_server
   ```
   Откройте: http://localhost:8000

2. Или запустить только агент в терминале:
   ```
   python -m agent.main
   ```
