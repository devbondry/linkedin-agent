# Общая память и команды

Общая папка `linkedin-agent-data` расположена рядом с исходной папкой `linkedin-agent`. Прочитай `profiles.json` и выбери профиль по `profiles.md`. Каждая зарегистрированная подпапка содержит свои `config.json`, `voice.md`, `data/posts.csv`, `data/contacts.csv` и `reports/`. Не импортируй тексты и контакты из другого профиля без явного указания владельца.

## Локальный помощник

В корне проекта LinkedIn:

```bash
python3 linkedin-agent/scripts/state.py profiles
python3 linkedin-agent/scripts/state.py use-profile it
python3 linkedin-agent/scripts/state.py --profile it status
python3 linkedin-agent/scripts/state.py --profile medical set-mode automation
python3 linkedin-agent/scripts/state.py --profile medical set-connection playwright
python3 linkedin-agent/scripts/state.py --profile medical plan-actions
python3 linkedin-agent/scripts/state.py --profile it queue
python3 linkedin-agent/scripts/state.py --profile medical record post --file /path/to/post.json
python3 linkedin-agent/scripts/state.py --profile it record contact --file /path/to/contact.json
python3 linkedin-agent/scripts/state.py --profile medical mark post --url 'https://www.linkedin.com/feed/update/urn:li:activity:123/' --status approved --evidence 'Владелец согласовал точный текст'
python3 linkedin-agent/scripts/state.py --profile it mark contact --url 'https://www.linkedin.com/in/example/' --status sent --evidence 'Владелец подтвердил отправку'
python3 linkedin-agent/scripts/state.py --profile it report --save
```

`--profile <id>` указывает на конкретную память и не изменяет общий активный выбор. Применяй его во всех командах одной задачи. Для отдельного тестового состояния укажи `--data-dir /path/to/test-data` без `--profile`. Для записи из stdin укажи `--file -`. `record` принимает один JSON-объект или массив объектов. Для команды `mark` дай прямую ссылку или идентификатор из очереди, `--evidence` с фактическим основанием изменения и `--at` для даты фактического действия. По умолчанию действия датируются текущим временем. Для исторической записи без известной даты используй `--at unknown`; дата не будет выдумываться.

Команды локального журнала выполняются без обращения к LinkedIn. При работе через Chrome и Playwright MCP применяй `begin-action`, `check-action` и `finish-action` по [browser-actions.md](browser-actions.md). `execute --live` и `sync-contact` дополнительно используют официальный LinkedIn API при наличии соответствующего подключения. `execute` без `--live` только проверяет и показывает запрос. Результаты возвращаются в JSON, отчёт — Markdown. Подробности режимов и выполнения в [execution.md](execution.md).

## Записи о постах

```json
{
  "url": "https://www.linkedin.com/feed/update/urn:li:activity:123/",
  "author": "Имя коллеги",
  "author_url": "https://www.linkedin.com/in/example/",
  "published_on": "2026-12-20",
  "visibility": "public",
  "category": "research",
  "topic": "Тема выбранного профиля",
  "source_evidence": "Краткое подтверждённое содержание исходной публикации",
  "evidence_url": "https://example.org/study",
  "decision_reason": "Почему это интересно целевой аудитории",
  "languages": ["ru", "en"],
  "drafts": {
    "ru": "Русский сопроводительный текст",
    "en": "English companion text"
  },
  "status": "draft"
}
```

Поля CSV `posts.csv`:

```text
id,url,author,author_url,published_on,visibility,category,topic,source_evidence,evidence_url,decision_reason,languages,drafts,status,api_urn,first_seen_at,updated_at,approved_at,completed_at,result_url,result_evidence,reservation_id,action_transport
```

Статусы подготовки: `new`, `needs_review`, `draft`, `skipped`. Статусы действия: `approved`, `unknown`, `published`. Категории: `research`, `event`, `achievement`, `news`, `opinion`, `other`. Видимость: `public`, `private`, `unknown`. Текст черновика требует публичного материала, причины выбора, источника и всех языковых версий из `languages`. Если поле `languages` не передано, CLI использует `repost_languages` выбранного профиля; прежний черновик сохраняет уже выбранные языки. Используй объект `drafts` с кодами языков. В CSV поля `languages` и `drafts` содержат сериализованные JSON-массив и JSON-объект. Прежние записи с `draft_en` и `draft_es` помощник читает и сохраняет в новом формате без потери текстов.

`api_urn` — необязательный для подготовки, обязательный для API-репоста идентификатор `urn:li:share:…` или `urn:li:ugcPost:…`, если исходная запись имеет другой ID. Указывай только проверенное сопоставление из разрешённого источника.

## Записи о контактах

```json
{
  "url": "https://www.linkedin.com/in/example/",
  "name": "Имя специалиста",
  "role": "Professional role",
  "organization": "Организация",
  "country": "Country",
  "language": "en",
  "source_url": "https://example.org/professional-profile",
  "source_evidence": "Проверяемый факт, связанный с профессиональной ролью",
  "reason": "Причина, по которой контакт соответствует аудитории",
  "connection_state": "not_connected",
  "note": "Personalized invitation text",
  "status": "draft"
}
```

Поля CSV `contacts.csv`:

```text
id,url,name,role,organization,country,language,source_url,source_evidence,reason,connection_state,note,status,api_urn,first_seen_at,updated_at,approved_at,sent_at,accepted_at,result_evidence,reservation_id,action_transport
```

Статусы подготовки: `found`, `verified`, `needs_review`, `draft`, `skipped`. Статусы действия: `approved`, `unknown`, `sent`, `accepted`, `replied`, `closed`. Состояние связи: `not_connected`, `pending`, `connected`, `unknown`. `sent` учитывает ожидающее приглашение, `accepted` и `replied` — подтверждённую связь. При записи истории не подставляй даты неизвестных событий.

`api_urn` — идентификатор получателя `urn:li:person:…`, сопоставленный с публичным URL через разрешённый источник. Для проверки готовности текстов он необязателен. Прежние схемы CSV читаются без потери истории; `init` обновляет заголовки при необходимости.

## Согласованность состояния

- Идентификатор поста — видимый `urn:li:activity:…` или нормализованная ссылка на оригинал. При получении URL разных форматов с одинаковым activity ID используй одну строку.
- Идентификатор контакта — нормализованная ссылка `https://www.linkedin.com/in/<slug>` без параметров и фрагмента. Один контакт — одна строка в текущем профессиональном профиле; другой профиль имеет собственную запись и состояние даже при одинаковом URL.
- Чужие комментарии, пересланные посты и исходная публикация могут иметь разные идентификаторы. Сопоставь оригинальную публикацию перед дедупликацией.
- Состояния `approved`, `published`, `sent`, `accepted`, `replied`, `closed` и `unknown` защищены от обычного обновления входными данными. Для согласованных черновиков изменение текста выполняется после явного возврата в `draft`. Для `unknown` сначала установи реальный результат и сохрани основание.
- При отсутствии локального CLI работай со стандартным CSV с заголовками только в подпапке выбранного профиля, не дублируй строку с тем же идентификатором, сохраняй неизменные поля и даты. При записи языковых версий соблюдай JSON-формат соответствующих ячеек. Одновременно работай с состоянием одного профиля в одной сессии. Если возможности записи нет, выдай JSON согласно схемам и ID профиля, отдельно укажи какие записи ещё нужно сохранить.
- `approved` появляется после согласования точного текста и адресата владельцем. `published` и `sent` требуют фактического подтверждения; `unknown` используется, когда результат не удалось установить. Возврат `unknown` в `draft` требует свидетельства, что действие не произошло.
- `plan-actions` определяет готовность по выбранному режиму. В `approval` допускается `approved`, в `automation` также `draft`. `browser_ready` показывает готовность для браузерного сценария независимо от наличия API. Внешний доступ проверяй непосредственно перед выполнением.
- `begin-action --transport native` или `--transport playwright` атомарно резервирует готовую запись как `unknown`, возвращает `reservation_id`, точный `text` и выбранный способ. `check-action` проверяет ID резервирования, режим и аккаунт перед заключительным нажатием. `finish-action` с тем же ID сохраняет `published`, `sent` или `unknown`, а при достоверной отмене (`not_sent`) восстанавливает предыдущее состояние без потери действующего согласования. `mark --reconcile` применяй для прерванной попытки после фактической сверки. Поля `reservation_id` и `action_transport` заполняет только исполнитель. API также резервирует запись перед запросом.
- Для приглашения `approved` должен быть подтверждён статус `connection_state=not_connected`; по готовым черновикам с неизвестной связью сначала требуется проверка. Если приглашение уже ожидает или контакт принят, актуализируй состояние по подтверждённым данным.
- Лимиты дневных и недельных приглашений учитываются в часовом поясе `config.json`. `null` означает, что владелец ещё не задал лимит; вывод должен показывать неизвестное значение. Фактически отправленные напрямую без записи в журнал тоже учитываются при сверке, иначе отчёт отражает только известные агенту действия.

Отчёт показывает количества по статусам, подтверждённые отправки/публикации, оставшуюся очередь, пропуски и вопросы. Невыполненные или неопределённые действия не засчитываются как успешные.
