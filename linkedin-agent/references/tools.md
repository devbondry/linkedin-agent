# Инструменты и подключение LinkedIn

## Выбор браузера

Используй доступные инструменты текущей AI-среды, ориентируясь на установленную конфигурацию и разрешения:

| Среда | Встроенное подключение | Дополнительное подключение |
|---|---|---|
| Codex Desktop | `@Chrome`, уже установленное расширение ChatGPT и разрешённые вкладки | Playwright MCP с официальным расширением |
| Claude Code / Desktop | Claude in Chrome и `/chrome` в Claude Code | Playwright MCP |
| Gemini Desktop для Mac | Локальная задача, доступ к выбранным папкам и управление Chrome через Computer Use при доступности функции на аккаунте | Playwright MCP через локальный Gemini CLI или Antigravity, если приложение Gemini Desktop не предоставляет локальный MCP |
| Antigravity | Встроенный браузер либо `/browser` с Chrome DevTools в зависимости от версии и аккаунта | Playwright MCP |
| Gemini CLI | Browser Agent в режиме `existing` при доступности версии | Playwright MCP / Chrome DevTools MCP |

В `config.json` → `browser` предпочтение может быть `auto`, `native`, `playwright`, `api` или `manual`. При `auto` сначала используй встроенное управление обычным Chrome, затем Playwright MCP с расширением обычного Chrome. Если оба браузерных инструмента недоступны, можно применить подключённый API. `native` или `playwright` явно выбирают браузерный инструмент, `api` выбирает программный исполнитель, `manual` оставляет действия владельцу. Если пользователь попросил конкретный способ для задачи, соблюдай выбор. Применяй обычную авторизацию браузера и доступы, предоставленные данной среде. Не переносить cookies, токены или пароль в Skill, CSV, историю, конфигурацию или текст сообщения.

```bash
python3 linkedin-agent/scripts/state.py --profile medical connection
python3 linkedin-agent/scripts/state.py --profile medical set-connection native
python3 linkedin-agent/scripts/state.py --profile medical set-connection playwright
python3 linkedin-agent/scripts/state.py --profile medical set-connection api
python3 linkedin-agent/scripts/state.py --profile medical set-connection auto
```

Для Playwright MCP используется официальный пакет `@playwright/mcp` в режиме `--extension`, с разрешением подключения через официальное расширение Playwright. Разрешение технически открывает доступ ко всему выбранному профилю браузера. Для тестирования используй выделенный Chrome-профиль с LinkedIn и укажи его каталог при настройке `setup.py --playwright --chrome-profile "Profile 1"` (подставь фактическое имя каталога). Владелец подтверждает подключение в расширении. Информация об установке находится в README. [Playwright Extension](https://github.com/microsoft/playwright/blob/main/packages/extension/README.md).

## Действия LinkedIn

- Для браузерного выполнения в обоих режимах используй доступные видимые элементы LinkedIn по [browser-actions.md](browser-actions.md). LinkedIn ограничивает неавторизованную автоматизацию сайта, включая приглашения, публикации, реакции и репосты. Пользователь выбирает браузерный способ. Учитывай правила платформы, состояние аккаунта и предоставленные разрешения. [Правила LinkedIn](https://www.linkedin.com/help/linkedin/answer/a1341387/prohibited-software-and-extensions).
- Для дополнительного программного выполнения `state.py execute` поддерживает репосты через [Posts API](https://learn.microsoft.com/en-us/linkedin/marketing/community-management/shares/posts-api?view=li-lms-2026-11) и приглашения через [Invitations API](https://learn.microsoft.com/en-us/linkedin/shared/integrations/communications/invitations), ограниченный согласованными партнёрами. Проверяй возможность конкретного API-действия для токена владельца. Подключение и режимы описаны в [execution.md](execution.md).
- Перед использованием аккаунта проверь соответствие текущей сессии Chrome значению `account.profile_url` выбранного профессионального профиля. Если открыт другой аккаунт, предложи владельцу вручную выбрать нужную сессию. Переключение настроек агента меняет логику и память, а авторизованный LinkedIn-аккаунт выбирается отдельно в браузере. Одновременно выполняется одна сессия работы с памятью и браузером конкретного аккаунта.
- При ручной авторизации, CAPTCHA или запросе 2FA делегируй эту часть владельцу. При лимите или ограничении останови соответствующие внешние действия. Недоступные разрешения не восполняй сменой браузерного инструмента.
- Перед выполнением проверь выбранный режим. При `approval` требуется согласование конкретного текста и адресата/оригинала. При `automation` готовые записи выполняются в рамках задачи и предоставленного доступа. Действующие разрешения среды применяются в обоих режимах. Зарезервируй запись и проверь фактический результат согласно `execution.md`.

Анализ, черновики, поиск в разрешённых профессиональных источниках, журнал и отчёт продолжают работать, если управление браузером недоступно. [Правила LinkedIn об автоматизации](https://www.linkedin.com/help/linkedin/answer/a1341387/prohibited-software-and-extensions).
