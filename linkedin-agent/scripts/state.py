#!/usr/bin/env python3
"""Local, provider-independent journal for the LinkedIn agent."""

import argparse
import csv
import io
import json
import os
import re
import sys
import tempfile
from collections import Counter
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import quote, unquote, urlsplit
from uuid import uuid4
from zoneinfo import ZoneInfo

if sys.version_info < (3, 11):
    sys.exit("LinkedIn Agent requires Python 3.11+. Run this script with python3.11 or newer.")

if os.name == "nt":
    import msvcrt
else:
    import fcntl


LEGACY_POST_INPUT = (
    "url", "author", "author_url", "published_on", "visibility", "category",
    "topic", "source_evidence", "evidence_url", "decision_reason", "draft_en",
    "draft_es", "status",
)
PREVIOUS_POST_INPUT = (
    "url", "author", "author_url", "published_on", "visibility", "category",
    "topic", "source_evidence", "evidence_url", "decision_reason", "languages",
    "drafts", "status",
)
PREVIOUS_CONTACT_INPUT = (
    "url", "name", "role", "organization", "country", "language", "source_url",
    "source_evidence", "reason", "connection_state", "note", "status",
)
POST_INPUT = (*PREVIOUS_POST_INPUT, "api_urn")
CONTACT_INPUT = (*PREVIOUS_CONTACT_INPUT, "api_urn")
API_FIELDS = {
    "post": ("id", *POST_INPUT, "first_seen_at", "updated_at", "approved_at",
             "completed_at", "result_url", "result_evidence"),
    "contact": ("id", *CONTACT_INPUT, "first_seen_at", "updated_at", "approved_at",
                "sent_at", "accepted_at", "result_evidence"),
}
FIELDS = {kind: (*fields, "reservation_id", "action_transport") for kind, fields in API_FIELDS.items()}
LEGACY_POST_FIELDS = ("id", *LEGACY_POST_INPUT, "first_seen_at", "updated_at", "approved_at",
                      "completed_at", "result_url", "result_evidence")
PREVIOUS_FIELDS = {
    kind: tuple(field for field in fields if field != "api_urn") for kind, fields in API_FIELDS.items()
}
INPUT_FIELDS = {"post": POST_INPUT, "contact": CONTACT_INPUT}
FILENAMES = {"post": "posts.csv", "contact": "contacts.csv"}
EDITABLE = {
    "post": {"new", "needs_review", "draft", "skipped"},
    "contact": {"found", "verified", "needs_review", "draft", "skipped"},
}
DEFAULT_STATUS = {"post": "new", "contact": "found"}
STATUSES = {
    "post": EDITABLE["post"] | {"approved", "published", "unknown"},
    "contact": EDITABLE["contact"] | {"approved", "sent", "accepted", "replied", "closed", "unknown"},
}
QUEUE_STATUSES = {"draft", "approved", "needs_review", "unknown"}
CONNECTION_STATES = {"not_connected", "pending", "connected", "unknown"}
POST_CATEGORIES = {"research", "event", "achievement", "news", "opinion", "other"}
POST_VISIBILITIES = {"public", "private", "unknown"}
URN = re.compile(r"urn:li:(activity|share|ugcpost):(\d+)", re.IGNORECASE)
ACTIVITY = re.compile(r"(?:^|[-_])activity-(\d+)(?:[-_]|$)", re.IGNORECASE)
PLACEHOLDER = re.compile(r"\{\{.+?\}\}|\[(?:TODO|ИМЯ|NAME|COMPANY|ОРГАНИЗАЦИЯ|ЛАБОРАТОРИЯ|MY TAKE)\]", re.IGNORECASE)
LANGUAGE_CODE = re.compile(r"[a-z]{2,3}(?:-[a-z0-9]{2,8})*")
PROFILE_ID = re.compile(r"[a-z0-9]+(?:-[a-z0-9]+)*")
EXECUTION_MODES = ("approval", "automation")
BROWSER_PREFERENCES = ("auto", "native", "playwright", "api", "manual")
ACTION_TRANSPORTS = ("native", "playwright", "api", "partner")
API_POST_URN = re.compile(r"urn:li:(?:share|ugcPost):\d+")
API_PERSON_URN = re.compile(r"urn:li:person:[A-Za-z0-9_-]+")

PROFILE_TEMPLATES = {
    "general": {
        "industry": "Professional networking",
        "topics": [],
        "target_roles": [],
        "repost_languages": ["en"],
        "outreach_languages": ["en"],
        "guidance": "Choose subjects and people that match the owner's verified professional goals.",
    },
    "it": {
        "industry": "Software engineering and information technology",
        "topics": ["software engineering", "developer tooling", "software architecture", "AI"],
        "target_roles": ["Software Engineer", "Engineering Manager", "Tech Lead", "Tech Recruiter"],
        "repost_languages": ["en"],
        "outreach_languages": ["en"],
        "guidance": "Prefer practical engineering content. Verify technical claims and avoid implying personal experience without evidence.",
    },
    "medical": {
        "industry": "Healthcare and life sciences",
        "topics": ["clinical research", "medical technology", "healthcare collaboration"],
        "target_roles": ["Physician", "Researcher", "Healthcare leader"],
        "repost_languages": ["en"],
        "outreach_languages": ["en"],
        "guidance": "Verify clinical claims using reliable sources. Preserve study limitations, avoid individualized medical advice, and exclude patient-identifiable information.",
    },
}


def now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def parse_moment(value):
    if value == "unknown":
        return ""
    if value == "now":
        return now()
    moment = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if moment.tzinfo is None:
        raise ValueError("Укажите дату и время ISO 8601 с часовым поясом или unknown.")
    return moment.astimezone(timezone.utc).isoformat(timespec="seconds")


def locate_data_dir(path):
    if path:
        return Path(path).expanduser().resolve()
    environment = os.environ.get("LINKEDIN_AGENT_HOME")
    if environment:
        return Path(environment).expanduser().resolve()
    project_data = Path(__file__).resolve().parents[2] / "linkedin-agent-data"
    if (project_data / "profiles.json").is_file() or (project_data / "config.json").is_file():
        return project_data
    installation = Path(__file__).resolve().parents[1] / "local-installation.json"
    if installation.is_file():
        data_dir = Path(json.loads(installation.read_text(encoding="utf-8"))["data_dir"]).expanduser().resolve()
        if not (data_dir / "profiles.json").is_file():
            raise ValueError(f"Локальная память установленного Skill не найдена: {data_dir}. Проверьте путь проекта.")
        return data_dir
    for parent in (Path.cwd(), *Path.cwd().parents):
        candidate = parent / "linkedin-agent-data"
        if (candidate / "profiles.json").is_file() or (candidate / "config.json").is_file():
            return candidate
    raise ValueError("Укажите --data-dir с общей папкой linkedin-agent-data.")


def get_registry(root):
    path = root / "profiles.json"
    if not path.is_file():
        return None
    registry = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(registry, dict) or not isinstance(registry.get("profiles"), dict):
        raise ValueError("profiles.json должен содержать объект profiles.")
    profiles = registry["profiles"]
    if not profiles or registry.get("active_profile") not in profiles:
        raise ValueError("active_profile должен указывать на существующий профиль.")
    paths = set()
    for identifier, profile in profiles.items():
        if not PROFILE_ID.fullmatch(identifier) or not isinstance(profile, dict):
            raise ValueError(f"Некорректная запись профиля: {identifier}")
        relative = profile.get("path")
        if not isinstance(relative, str) or Path(relative).is_absolute():
            raise ValueError(f"Профиль {identifier}: нужен относительный path.")
        path = (root / relative).resolve()
        if not path.is_relative_to(root) or path == root or path in paths or not (path / "config.json").is_file():
            raise ValueError(f"Профиль {identifier}: отдельная рабочая папка не найдена или повторяется.")
        paths.add(path)
    return registry


def resolve_profile(root, registry, requested):
    if registry is None:
        config = get_config(root)
        if requested and requested != config.get("profile_id"):
            raise ValueError("Для переключения укажите общую папку с profiles.json.")
        return root, config
    identifier = requested or registry["active_profile"]
    if identifier not in registry["profiles"]:
        raise ValueError(f"Профиль {identifier} не найден. Используйте команду profiles.")
    profile = registry["profiles"][identifier]
    data_dir = (root / profile["path"]).resolve()
    config = get_config(data_dir)
    if config.get("profile_id") != identifier:
        raise ValueError(f"profile_id в {data_dir / 'config.json'} не соответствует {identifier}.")
    return data_dir, config


def language_code(value):
    if not isinstance(value, str) or not LANGUAGE_CODE.fullmatch(value.strip().lower()):
        raise ValueError("Язык должен быть кодом вроде en, ru, es или pt-br.")
    return value.strip().lower()


def language_list(value):
    if not isinstance(value, list) or not value:
        raise ValueError("Укажите непустой список кодов языков.")
    languages = [language_code(item) for item in value]
    if len(set(languages)) != len(languages):
        raise ValueError("Коды языков не должны повторяться.")
    return languages


def draft_map(value):
    if not isinstance(value, dict):
        raise ValueError("drafts должен быть объектом с кодами языков и текстами.")
    drafts = {}
    for key, text in value.items():
        language = language_code(key)
        if language in drafts or not isinstance(text, str):
            raise ValueError("Языки черновика должны быть уникальны, тексты — строками.")
        drafts[language] = text.strip()
    return drafts


def get_config(data_dir):
    with (data_dir / "config.json").open(encoding="utf-8") as file:
        return validate_config(json.load(file))


def validate_config(config):
    if not isinstance(config, dict):
        raise ValueError("config.json должен содержать объект JSON.")
    config.setdefault("execution_mode", "approval")
    if config["execution_mode"] not in EXECUTION_MODES:
        raise ValueError("execution_mode: используйте approval или automation.")
    config.setdefault("browser", "auto")
    if config["browser"] not in BROWSER_PREFERENCES:
        raise ValueError("browser: используйте auto, native, playwright, api или manual.")
    for key in ("daily_invite_limit", "weekly_invite_limit"):
        value = config.get(key)
        if value is not None and (type(value) is not int or value < 0):
            raise ValueError(f"{key}: нужен неотрицательный int или null.")
    maximum = config.get("invite_note_max_chars", 200)
    if type(maximum) is not int or maximum <= 0:
        raise ValueError("invite_note_max_chars: нужен положительный int.")
    ZoneInfo(config.get("timezone", "UTC"))
    config["repost_languages"] = language_list(config.get("repost_languages", ["en", "es"]))
    config["outreach_languages"] = language_list(config.get("outreach_languages", ["es", "en"]))
    return config


@contextmanager
def file_lock(path):
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a+b") as lock:
        if os.name == "nt":
            if lock.seek(0, os.SEEK_END) == 0:
                lock.write(b"\0")
                lock.flush()
            lock.seek(0)
            msvcrt.locking(lock.fileno(), msvcrt.LK_LOCK, 1)
        else:
            fcntl.flock(lock.fileno(), fcntl.LOCK_EX)
        try:
            yield
        finally:
            if os.name == "nt":
                lock.seek(0)
                msvcrt.locking(lock.fileno(), msvcrt.LK_UNLCK, 1)
            else:
                fcntl.flock(lock.fileno(), fcntl.LOCK_UN)


def locked(data_dir):
    return file_lock(data_dir / "data" / ".state.lock")


def registry_locked(root):
    return file_lock(root / ".profiles.lock")


def atomic_write(path, content):
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", newline="",
                                         dir=path.parent, delete=False) as file:
            temporary = Path(file.name)
            file.write(content)
            file.flush()
            os.fsync(file.fileno())
        os.replace(temporary, path)
    finally:
        if temporary is not None and temporary.exists():
            temporary.unlink()


def table_path(data_dir, kind):
    return data_dir / "data" / FILENAMES[kind]


def read_table(data_dir, kind):
    path = table_path(data_dir, kind)
    if not path.exists():
        return {}
    with path.open(encoding="utf-8-sig", newline="") as file:
        reader = csv.DictReader(file)
        legacy = kind == "post" and reader.fieldnames == list(LEGACY_POST_FIELDS)
        previous = reader.fieldnames == list(PREVIOUS_FIELDS[kind])
        api_schema = reader.fieldnames == list(API_FIELDS[kind])
        if not legacy and not previous and not api_schema and reader.fieldnames != list(FIELDS[kind]):
            raise ValueError(f"Неожиданные столбцы в {path.name}. Проверьте схему memory.md.")
        rows = {}
        for row in reader:
            if None in row or any(value is None for value in row.values()):
                raise ValueError(f"Повреждённая строка в {path.name}.")
            identifier = row["id"]
            expected, _ = identity(kind, row["url"])
            if not identifier or identifier != expected or identifier in rows:
                raise ValueError(f"Отсутствующий, неверный или повторяющийся ID в {path.name}: {identifier}")
            if row["status"] not in STATUSES[kind]:
                raise ValueError(f"Неизвестный статус в {path.name}: {row['status']}")
            if legacy:
                row["drafts"] = json.dumps({"en": row.pop("draft_en"), "es": row.pop("draft_es")},
                                           ensure_ascii=False, sort_keys=True)
                row["languages"] = json.dumps(["en", "es"])
            if legacy or previous:
                row["api_urn"] = ""
            if legacy or previous or api_schema:
                row["reservation_id"] = ""
                row["action_transport"] = ""
            if row["reservation_id"] and row["status"] != "unknown":
                raise ValueError(f"Несогласованное резервирование записи {identifier}.")
            if row["action_transport"] and row["action_transport"] not in ACTION_TRANSPORTS:
                raise ValueError(f"Неизвестный способ выполнения действия для {identifier}.")
            rows[identifier] = row
        return rows


def write_table(data_dir, kind, rows):
    output = io.StringIO(newline="")
    writer = csv.DictWriter(output, fieldnames=FIELDS[kind], lineterminator="\n")
    writer.writeheader()
    writer.writerows(rows.values())
    atomic_write(table_path(data_dir, kind), output.getvalue())


def table_needs_init(data_dir, kind):
    path = table_path(data_dir, kind)
    if not path.exists():
        return True
    with path.open(encoding="utf-8-sig", newline="") as file:
        return next(csv.reader(file), []) != list(FIELDS[kind])


def linkedin_path(url):
    parts = urlsplit(url.strip())
    host = parts.hostname or ""
    if (parts.scheme not in {"http", "https"} or parts.username or parts.password
            or not (host == "linkedin.com" or host.endswith(".linkedin.com"))):
        raise ValueError("Требуется полная ссылка на linkedin.com.")
    path = unquote(parts.path).rstrip("/")
    if any(character.isspace() for character in path) or "\\" in path:
        raise ValueError("Некорректный путь в LinkedIn URL.")
    return path


def identity(kind, value):
    value = value.strip()
    if kind == "post" and (match := URN.fullmatch(value)):
        urn_type = "ugcPost" if match[1].lower() == "ugcpost" else match[1].lower()
        identifier = f"urn:li:{urn_type}:{match[2]}"
        return identifier, f"https://www.linkedin.com/feed/update/{identifier}/"

    path = linkedin_path(value)
    if kind == "contact":
        match = re.fullmatch(r"/in/([^/]+)", path, re.IGNORECASE)
        if not match or match[1] in {".", ".."}:
            raise ValueError("Для контакта нужна ссылка на профиль /in/<slug>.")
        slug = quote(match[1].casefold(), safe="-._~")
        url = f"https://www.linkedin.com/in/{slug}/"
        return url, url

    if path.startswith("/feed/update/"):
        match = URN.fullmatch(path.removeprefix("/feed/update/"))
        if match:
            return identity(kind, match[0])
    if path.startswith("/posts/"):
        slug = path.removeprefix("/posts/")
        if not slug or "/" in slug or slug in {".", ".."}:
            raise ValueError("Некорректная ссылка на публикацию /posts/.")
        if match := ACTIVITY.search(slug):
            return identity(kind, f"urn:li:activity:{match[1]}")
        url = "https://www.linkedin.com/posts/" + quote(slug, safe="-._~") + "/"
        return url, url
    raise ValueError("Для поста нужна ссылка /feed/update/urn:li:… или /posts/.")


def require_fields(row, keys):
    missing = [key for key in keys if not row.get(key, "").strip()]
    if missing:
        raise ValueError("Для готового черновика заполните: " + ", ".join(missing))


def require_ready(kind, row, config):
    if kind == "post":
        require_fields(row, ("author", "category", "topic", "source_evidence", "decision_reason"))
        if row["visibility"] != "public":
            raise ValueError("Готовый репост требует подтверждённой публичной видимости.")
        languages = language_list(json.loads(row["languages"]) if row["languages"] else config["repost_languages"])
        drafts = draft_map(json.loads(row["drafts"]) if row["drafts"] else {})
        missing = [language for language in languages if not drafts.get(language)]
        if missing:
            raise ValueError("Для готового черновика нужны языковые версии: " + ", ".join(missing))
        texts = drafts.values()
    else:
        require_fields(row, ("name", "role", "organization", "language", "source_url",
                             "source_evidence", "reason", "note"))
        if language_code(row["language"]) not in config["outreach_languages"]:
            raise ValueError("Язык приглашения должен быть указан в outreach_languages.")
        maximum = config.get("invite_note_max_chars", 200)
        if len(row["note"]) > maximum:
            raise ValueError(f"Приглашение содержит {len(row['note'])} символов, лимит {maximum}.")
        if row["connection_state"] in {"connected", "pending"}:
            raise ValueError("Связь уже установлена или приглашение ожидает; обновите статус контакта.")
        texts = (row["note"],)
    if any(PLACEHOLDER.search(text) for text in texts):
        raise ValueError("Готовый текст содержит незаполненный шаблон.")


def update_row(kind, payload, rows, config):
    if not isinstance(payload, dict):
        raise ValueError("Каждая входная запись должна быть объектом JSON.")
    payload = dict(payload)
    legacy_drafts = {}
    if kind == "post":
        for language in ("en", "es"):
            key = f"draft_{language}"
            if key in payload:
                value = payload.pop(key)
                if value is not None and not isinstance(value, str):
                    raise ValueError(f"{key} должен быть текстом или null.")
                legacy_drafts[language] = (value or "").strip()
    extra = set(payload) - set(INPUT_FIELDS[kind])
    if extra:
        raise ValueError("Неизвестные или защищённые поля: " + ", ".join(sorted(extra)))
    incoming_drafts = None
    incoming_languages = None
    if kind == "post":
        if "drafts" in payload:
            incoming_drafts = draft_map(payload.pop("drafts"))
            if any(language in incoming_drafts and incoming_drafts[language] != text
                   for language, text in legacy_drafts.items()):
                raise ValueError("drafts и прежние поля draft_en/draft_es содержат разные тексты.")
        if "languages" in payload:
            incoming_languages = language_list(payload.pop("languages"))
    if any(value is not None and not isinstance(value, str) for value in payload.values()):
        raise ValueError("Поля записи должны быть текстом или null.")
    payload = {key: (value or "").strip() for key, value in payload.items()}
    identifier, url = identity(kind, payload.get("url", ""))
    payload["url"] = url
    old = rows.get(identifier)
    if old and old["status"] not in EDITABLE[kind]:
        return {"id": identifier, "status": old["status"], "result": "protected"}

    requested = payload.pop("status", "")
    if requested and requested not in EDITABLE[kind]:
        raise ValueError("Для статусов согласования и результата используйте mark.")

    row = dict(old) if old else dict.fromkeys(FIELDS[kind], "")
    row.update(payload)
    row["id"] = identifier
    if requested == DEFAULT_STATUS[kind] and old:
        requested = ""
    row["status"] = requested or (old["status"] if old else DEFAULT_STATUS[kind])

    api_urn = row["api_urn"]
    api_pattern = API_POST_URN if kind == "post" else API_PERSON_URN
    if api_urn and not api_pattern.fullmatch(api_urn):
        raise ValueError(f"Некорректный api_urn для {kind}.")
    if kind == "post" and API_POST_URN.fullmatch(identifier) and api_urn and api_urn != identifier:
        raise ValueError("api_urn не соответствует идентификатору исходной публикации.")

    if kind == "post":
        row["visibility"] = row["visibility"] or "unknown"
        if row["visibility"] not in POST_VISIBILITIES:
            raise ValueError("visibility должна быть public, private или unknown.")
        if row["category"] and row["category"] not in POST_CATEGORIES:
            raise ValueError("Неизвестная категория поста.")
        drafts = draft_map(json.loads(row["drafts"]) if row["drafts"] else {})
        if incoming_drafts is not None:
            drafts = incoming_drafts
        drafts.update(legacy_drafts)
        languages = incoming_languages or (language_list(json.loads(row["languages"]))
                                           if row["languages"] else config["repost_languages"])
        row["languages"] = json.dumps(languages, ensure_ascii=False)
        row["drafts"] = json.dumps(drafts, ensure_ascii=False, sort_keys=True)
    else:
        row["connection_state"] = row["connection_state"] or "unknown"
        if row["connection_state"] not in CONNECTION_STATES:
            raise ValueError("Неизвестное состояние связи.")
        if row["language"]:
            row["language"] = language_code(row["language"])
    if row["status"] == "draft":
        require_ready(kind, row, config)
    if old == row:
        return {"id": identifier, "status": row["status"], "result": "unchanged"}
    timestamp = now()
    row["first_seen_at"] = row["first_seen_at"] or timestamp
    row["updated_at"] = timestamp
    rows[identifier] = row
    return {"id": identifier, "status": row["status"], "result": "updated" if old else "inserted"}


def change_status(kind, row, status, evidence, moment, result_url, config, explicit_date=False):
    current = row["status"]
    if status == current:
        date_field = {"published": "completed_at", "sent": "sent_at", "accepted": "accepted_at"}.get(status)
        if explicit_date and date_field and moment and not row[date_field]:
            row[date_field] = moment
            row["updated_at"] = now()
            row["result_evidence"] = evidence
            return "updated"
        return "unchanged"
    if status not in STATUSES[kind]:
        raise ValueError(f"Статус {status} недоступен для {kind}.")

    if status == "approved":
        if current != "draft":
            raise ValueError("Согласовать можно готовый черновик.")
        require_ready(kind, row, config)
        if kind == "contact" and row["connection_state"] != "not_connected":
            raise ValueError("Сначала подтвердите отсутствие связи и ожидающего приглашения.")
        row["approved_at"] = now()
    elif status == "draft":
        if current not in {"approved", "unknown"}:
            raise ValueError("Возврат в черновик доступен после согласования или сверки неизвестного результата.")
        require_ready(kind, row, config)
        row["approved_at"] = ""
    elif status == "unknown":
        if current not in {"draft", "approved"}:
            raise ValueError("Неопределённый результат относится к ранее подготовленному действию.")
    elif status == "skipped":
        if current not in EDITABLE[kind] | {"approved"}:
            raise ValueError("Нельзя пропустить уже выполненное или неопределённое действие.")
        row["approved_at"] = ""
    elif kind == "post" and status == "published":
        if current not in EDITABLE[kind] | {"approved", "unknown"}:
            raise ValueError("Публикация уже зарегистрирована.")
        row["completed_at"] = moment
        if result_url:
            _, row["result_url"] = identity("post", result_url)
    elif kind == "contact" and status == "sent":
        if current not in EDITABLE[kind] | {"approved", "unknown"}:
            raise ValueError("Контакт уже имеет подтверждённую историю отправки или связи.")
        if row["connection_state"] == "connected":
            raise ValueError("Контакт уже установлен; используйте accepted для сверки.")
        row["sent_at"] = moment
        row["connection_state"] = "pending"
    elif kind == "contact" and status == "accepted":
        if current in {"replied", "closed"}:
            raise ValueError("Состояние контакта уже продвинулось дальше принятия.")
        row["accepted_at"] = moment
        row["connection_state"] = "connected"
    elif kind == "contact" and status == "replied":
        if current not in {"sent", "accepted"}:
            raise ValueError("Ответ относится к ранее отправленному приглашению или установленному контакту.")
        row["connection_state"] = "connected"
    elif kind == "contact" and status == "closed":
        pass
    else:
        raise ValueError("Используйте record для редактируемых состояний подготовки.")

    row["status"] = status
    row["updated_at"] = now()
    row["result_evidence"] = evidence
    return "updated"


def local_date(value, zone):
    if not value:
        return None
    return datetime.fromisoformat(value).astimezone(zone).date()


def action_guard(kind, row, config, tables):
    """Check readiness and current profile settings before an external action."""
    mode = config["execution_mode"]
    allowed = {"approved", "draft"} if mode == "automation" else {"approved"}
    if row["status"] not in allowed:
        if row["status"] == "draft":
            raise ValueError("В режиме согласования сначала нужен согласованный черновик.")
        raise ValueError(f"Запись {row['status']} недоступна к выполнению.")
    account = config.get("account", {})
    if not account.get("confirmed") or not account.get("profile_url"):
        raise ValueError("Нужно подтвердить LinkedIn-профиль владельца.")
    require_ready(kind, row, config)
    api_pattern = API_POST_URN if kind == "post" else API_PERSON_URN
    target = row.get("api_urn") or (row["id"] if api_pattern.fullmatch(row["id"]) else "")
    completed = {"unknown", "published"} if kind == "post" else {"unknown", "sent", "accepted", "replied", "closed"}
    if target and any(other["id"] != row["id"] and other["status"] in completed and
                      (other.get("api_urn") or other["id"]) == target for other in tables[kind].values()):
        raise ValueError("Обнаружена другая запись для того же объекта LinkedIn с выполненным или неизвестным результатом.")
    if kind != "contact":
        return
    if row["connection_state"] != "not_connected":
        raise ValueError("Приглашение требует подтверждённого отсутствия связи и ожидающей заявки.")
    if identity("contact", account["profile_url"])[0] == row["id"]:
        raise ValueError("Нельзя приглашать собственный аккаунт.")
    zone = ZoneInfo(config.get("timezone", "UTC"))
    today = datetime.now(zone).date()
    week_start = today - timedelta(days=today.weekday())
    dates = []
    for contact in tables["contact"].values():
        timestamp = contact["sent_at"]
        if not timestamp and contact["status"] == "unknown":
            timestamp = contact["updated_at"]
        if timestamp:
            dates.append(local_date(timestamp, zone))
    for key, used in (("daily_invite_limit", sum(day == today for day in dates)),
                      ("weekly_invite_limit", sum(week_start <= day <= today for day in dates))):
        limit = config.get(key)
        if limit is not None and used >= limit:
            raise ValueError(f"Достигнут лимит {key} ({limit}).")


def action_plan(tables, config):
    result = []
    for kind, table in tables.items():
        for row in table.values():
            if row["status"] not in QUEUE_STATUSES:
                continue
            try:
                action_guard(kind, row, config, tables)
                reason = ""
            except ValueError as exc:
                reason = str(exc)
            api_reason = reason
            if not reason:
                try:
                    from linkedin_api import create_request, settings
                    create_request(kind, row, config)
                    if not os.environ.get(settings(config, kind)["access_token_env"], "").strip():
                        raise ValueError("OAuth-токен выбранного профиля не подключён.")
                except ValueError as exc:
                    api_reason = str(exc)
                except ImportError:
                    api_reason = "Дополнительный API-исполнитель недоступен."
            browser_reason = reason
            if not browser_reason and config["browser"] == "manual":
                browser_reason = "Владелец выбрал ручное выполнение через браузер."
            result.append({"kind": kind, "id": row["id"], "url": row["url"],
                           "status": row["status"], "ready": not reason, "reason": reason,
                           "browser_ready": not browser_reason, "browser_reason": browser_reason,
                           "api_ready": not api_reason, "api_reason": api_reason})
    return {"execution_mode": config["execution_mode"], "browser": config["browser"], "actions": result}


BROWSER_OBSERVATIONS = ("unknown", "unavailable", "available", "connected", "login_required",
                        "wrong_account", "blocked")
STOP_REASONS = {
    "unknown": "",
    "platform_policy": "ИИ остановился из-за отсутствия подтверждённого разрешения LinkedIn на автоматизацию.",
    "client_permission": "ИИ сообщил об ограничении доступа в текущем клиенте.",
    "platform_limit": "LinkedIn показал ограничение на отправку приглашений.",
    "site_error": "LinkedIn показал ошибку при выполнении действия.",
}


def invitation_api_status(config):
    from linkedin_api import settings

    try:
        api = settings(config, "contact")
    except ValueError as error:
        return {"configured": False, "reason": str(error)}
    if not os.environ.get(api["access_token_env"], "").strip():
        return {"configured": False, "reason": "OAuth-токен выбранного профиля не подключён."}
    return {"configured": True, "reason": ""}


def diagnose_invitations(config, contacts, args):
    """Summarize local records and separately label observations supplied by the AI client."""
    from updates import installed_version

    actions = action_plan({"contact": contacts}, config)["actions"]
    counts = Counter(row["status"] for row in contacts.values())
    api = invitation_api_status(config)
    browser_ready = sum(action["browser_ready"] for action in actions)
    api_ready = sum(action["api_ready"] for action in actions)
    observations = {"native": args.chrome, "playwright": args.playwright}
    selected = config["browser"]
    candidates = list(observations.values()) if selected == "auto" else [observations.get(selected)]

    findings = []
    if args.stop != "unknown":
        findings.append(STOP_REASONS[args.stop])
    if args.attempt == "not_attempted":
        findings.append("В этой задаче попытки отправки не было.")
    elif args.attempt == "rejected":
        findings.append("В этом чате зафиксирован отказ LinkedIn после попытки отправки.")
    elif args.attempt == "attempted":
        findings.append("В этом чате была попытка отправки. Сверьте результат с журналом.")
    if counts["unknown"]:
        findings.append("Есть записи с неизвестным исходом. Сверьте их с LinkedIn перед повторной отправкой.")
    if not actions:
        findings.append("В очереди нет приглашений. Статусы в журнале относятся к истории профиля.")
    elif selected == "manual":
        findings.append("В профиле выбрана ручная отправка.")
    elif selected == "api" and not api_ready:
        findings.append("Выбран API. Сейчас нет готовых к отправке через API приглашений.")
    elif not browser_ready and not api_ready:
        findings.append("Проверьте причины блокировки записей в очереди.")
    elif selected != "api" and "connected" not in candidates:
        if selected == "auto" and api_ready:
            findings.append("Есть записи с настроенным API. Разрешение и фактический доступ не проверялись.")
        if "wrong_account" in candidates:
            findings.append("Открыт другой LinkedIn-аккаунт.")
        elif "login_required" in candidates:
            findings.append("LinkedIn запрашивает вход в аккаунт.")
        elif "blocked" in candidates:
            findings.append("Клиент ограничил доступ к браузеру.")
        elif "unknown" in candidates:
            findings.append("Доступ к выбранному браузеру не подтверждён в текущем чате.")
        elif "available" in candidates:
            findings.append("Инструмент доступен, но вход в нужный аккаунт не подтверждён.")
        else:
            findings.append("Подключение к нужному аккаунту через выбранный браузер недоступно.")
    if actions and args.attempt == "unknown":
        findings.append("По доступным данным неизвестно, была ли попытка отправки в этой задаче.")
    if actions and args.stop == "unknown" and args.attempt == "not_attempted" and (browser_ready or api_ready):
        findings.append("Причина остановки до отправки в истории чата не указана.")

    return {
        "version": installed_version(Path(__file__).resolve().parents[1]),
        "execution_mode": config["execution_mode"],
        "browser": selected,
        "account_confirmed_in_config": bool(config.get("account", {}).get("confirmed")),
        "journal": {
            "statuses": dict(counts),
            "sent_with_date": sum(bool(row["sent_at"]) for row in contacts.values()),
            "pending": sum(row["connection_state"] == "pending" for row in contacts.values()),
            "active_reservations": sum(bool(row["reservation_id"]) for row in contacts.values()),
            "returned_to_queue": sum(bool(row["action_transport"]) and row["status"] in {"approved", "draft"}
                                     for row in contacts.values()),
        },
        "queue": {
            "total": len(actions),
            "browser_ready": browser_ready,
            "api_ready": api_ready,
            "browser_reasons": dict(Counter(a["browser_reason"] for a in actions if a["browser_reason"])),
            "api_reasons": dict(Counter(a["api_reason"] for a in actions if a["api_reason"])),
        },
        "invitations_api": api,
        "observed_in_chat": {"client": args.client, "chrome": args.chrome, "playwright": args.playwright,
                             "attempt": args.attempt, "stop": args.stop},
        "findings": findings,
    }


def reserve_action(kind, row, evidence, tables, config, data_dir, transport, reservation_id=""):
    action_guard(kind, row, config, tables)
    change_status(kind, row, "unknown", evidence, now(), "", config)
    row["action_transport"] = transport
    row["reservation_id"] = reservation_id
    write_table(data_dir, kind, tables[kind])


def get_row(kind, url, tables):
    identifier, _ = identity(kind, url)
    if identifier not in tables[kind]:
        raise ValueError("Запись не найдена. Сначала добавьте исходные данные.")
    return tables[kind][identifier]


def verify_browser_account(config, account_url):
    account = config.get("account", {})
    profile_url = account.get("profile_url")
    if not account.get("confirmed") or not profile_url or identity("contact", profile_url)[0] != identity("contact", account_url)[0]:
        raise ValueError("Авторизованный LinkedIn-аккаунт не соответствует выбранному профилю.")


def action_text(kind, row):
    if kind == "contact":
        return row["note"]
    drafts = json.loads(row["drafts"])
    return "\n\n".join(drafts[language] for language in json.loads(row["languages"]))


def verify_reservation(row, reservation_id):
    if row["status"] != "unknown" or not reservation_id or row["reservation_id"] != reservation_id:
        raise ValueError("Резервирование не действует. Сначала сверьте фактический результат.")


def finish_action(kind, row, args, tables, config, data_dir):
    verify_reservation(row, args.reservation_id)
    evidence = args.evidence.strip()
    if not evidence:
        raise ValueError("Нужно подтверждение результата в LinkedIn.")
    if args.outcome == "not_sent":
        row["status"] = "approved" if row["approved_at"] else "draft"
        result = "restored"
    elif args.outcome == "unknown":
        result = "unknown"
    else:
        expected = "published" if kind == "post" else "sent"
        if args.outcome != expected:
            raise ValueError(f"Для {kind} ожидается подтверждённый результат {expected}.")
        change_status(kind, row, expected, evidence, parse_moment(args.at or "now"),
                      args.result_url, config, explicit_date=args.at is not None)
        result = "confirmed"
    row["reservation_id"] = ""
    row["updated_at"] = now()
    row["result_evidence"] = evidence
    write_table(data_dir, kind, tables[kind])
    return {"id": row["id"], "status": row["status"], "result": result,
            "action_transport": row["action_transport"]}


def execute_action(kind, row, config, tables, data_dir, live):
    from linkedin_api import APIError, LinkedInAPI, create_request

    action_guard(kind, row, config, tables)
    request = create_request(kind, row, config)
    if not live:
        return {"id": row["id"], "status": row["status"], "result": "dry_run",
                "execution_mode": config["execution_mode"], "request": request}

    client = LinkedInAPI(config, kind)
    client.preflight(kind, row)
    previous = dict(row)
    reserve_action(kind, row, "API-запрос зарезервирован, результат ещё не подтверждён.",
                   tables, config, data_dir, "api")
    try:
        result_urn = client.create(kind, request)
    except APIError as exc:
        if exc.rejected:
            row.update(previous)
        row["updated_at"] = now()
        row["result_evidence"] = str(exc)
        write_table(data_dir, kind, tables[kind])
        return {"id": row["id"], "status": row["status"],
                "result": "rejected" if exc.rejected else "unknown", "error": str(exc)}

    status = "published" if kind == "post" else "sent"
    result_url = f"https://www.linkedin.com/feed/update/{result_urn}/" if kind == "post" else ""
    change_status(kind, row, status, f"LinkedIn API подтвердил {result_urn}.", now(), result_url, config)
    write_table(data_dir, kind, tables[kind])
    return {"id": row["id"], "status": status, "result": "confirmed", "result_urn": result_urn}


def sync_contact(row, config, tables, data_dir):
    from linkedin_api import LinkedInAPI, target_urn

    if not config.get("account", {}).get("confirmed"):
        raise ValueError("Сначала подтвердите профиль владельца.")
    if row["reservation_id"]:
        raise ValueError("Действие ещё зарезервировано. Сначала подтвердите его результат.")
    client = LinkedInAPI(config, "contact")
    client.verify_account()
    target = target_urn("contact", row)
    invitations = [item for item in client.invitations(target, "inviter")
                   if item.get("invitee") == target]
    if not invitations or row["status"] in {"replied", "closed"}:
        return {"id": row["id"], "status": row["status"], "result": "unchanged"}
    invitation = max(invitations, key=lambda item: item.get("lastModified") or item.get("created") or 0)
    remote_state = invitation.get("state")
    evidence = f"LinkedIn API подтвердил состояние {remote_state} для {invitation.get('id', target)}."
    previous = dict(row)
    sent_at = invitation.get("sentAt")
    sent_moment = datetime.fromtimestamp(sent_at / 1000, timezone.utc).isoformat(timespec="seconds") if type(sent_at) is int and sent_at > 0 else ""
    if remote_state == "ACCEPTED":
        change_status("contact", row, "accepted", evidence, "", "", config)
        if sent_moment and not row["sent_at"]:
            row["sent_at"] = sent_moment
    elif remote_state in {"PENDING", "SENT"} and row["status"] != "accepted":
        change_status("contact", row, "sent", evidence, sent_moment, "", config, explicit_date=bool(sent_moment))
    elif remote_state in {"REJECTED", "IGNORED", "WITHDRAWN", "EXPIRED", "BLOCKED", "BOUNCED", "ABORTED"} and row["status"] != "accepted":
        change_status("contact", row, "closed", evidence, "", "", config)
        row["connection_state"] = "not_connected"
        if sent_moment and not row["sent_at"]:
            row["sent_at"] = sent_moment
    if row != previous:
        row["updated_at"] = now()
        write_table(data_dir, "contact", tables["contact"])
    return {"id": row["id"], "status": row["status"], "result": "updated" if row != previous else "unchanged",
            "remote_state": remote_state}


def summarize(posts, contacts, config):
    zone = ZoneInfo(config.get("timezone", "UTC"))
    today = datetime.now(zone).date()
    start_of_week = today - timedelta(days=today.weekday())
    sent_dates = [local_date(row["sent_at"], zone) for row in contacts.values()]
    completed_dates = [local_date(row["completed_at"], zone) for row in posts.values()]
    sent_today = sum(day == today for day in sent_dates)
    sent_week = sum(day is not None and start_of_week <= day <= today for day in sent_dates)
    daily = config.get("daily_invite_limit")
    weekly = config.get("weekly_invite_limit")
    return {
        "profile_id": config.get("profile_id"),
        "profile_name": config.get("profile_name"),
        "execution_mode": config["execution_mode"],
        "browser": config["browser"],
        "account_name": config.get("account", {}).get("name"),
        "repost_languages": config["repost_languages"],
        "outreach_languages": config["outreach_languages"],
        "date": today.isoformat(),
        "timezone": str(zone),
        "account_confirmed": config.get("account", {}).get("confirmed", False),
        "posts": dict(Counter(row["status"] for row in posts.values())),
        "contacts": dict(Counter(row["status"] for row in contacts.values())),
        "new_posts_today": sum(local_date(row["first_seen_at"], zone) == today for row in posts.values()),
        "new_contacts_today": sum(local_date(row["first_seen_at"], zone) == today for row in contacts.values()),
        "confirmed_publications_today": sum(day == today for day in completed_dates),
        "confirmed_invitations_today": sent_today,
        "confirmed_invitations_this_week": sent_week,
        "pending_invitations": sum(row["connection_state"] == "pending" for row in contacts.values()),
        "pending_with_unknown_date": sum(row["connection_state"] == "pending" and not row["sent_at"]
                                         for row in contacts.values()),
        "daily_invite_limit": daily,
        "weekly_invite_limit": weekly,
        "daily_remaining_from_journal": None if daily is None else max(0, daily - sent_today),
        "weekly_remaining_from_journal": None if weekly is None else max(0, weekly - sent_week),
        "waiting_for_review": sum(row["status"] in {"draft", "needs_review"}
                                  for row in [*posts.values(), *contacts.values()]),
    }


def make_report(posts, contacts, config):
    summary = summarize(posts, contacts, config)
    profile = summary.get("profile_name") or summary.get("account_name") or "Профиль"
    mode_label = "Автоматизация" if summary["execution_mode"] == "automation" else "Согласование"
    lines = [f"# LinkedIn — {profile} — {summary['date']}", "", f"Часовой пояс — {summary['timezone']}",
             f"Режим — {mode_label}", f"Подключение — {summary['browser']}", "",
             f"Новые публикации за день — {summary['new_posts_today']}, новые контакты — {summary['new_contacts_today']}.", "",
             "## Подтверждённые действия", "",
             f"- Репосты сегодня — {summary['confirmed_publications_today']}",
             f"- Приглашения сегодня — {summary['confirmed_invitations_today']}",
             f"- Приглашения за неделю — {summary['confirmed_invitations_this_week']}",
             f"- Приглашения в ожидании — {summary['pending_invitations']}",
             f"- Ожидающие приглашения без известной даты — {summary['pending_with_unknown_date']}", "",
             "Количество отражает зафиксированную в общей памяти историю.", "", "## Лимиты", ""]
    for label, key in (("Дневной остаток", "daily_remaining_from_journal"),
                       ("Недельный остаток", "weekly_remaining_from_journal")):
        amount = summary[key]
        lines.append(f"- {label} — {amount if amount is not None else 'требует уточнения'}")
    for title, kind, rows in (("Публикации", "posts", posts), ("Контакты", "contacts", contacts)):
        lines.extend(["", f"## {title}", ""])
        counts = summary[kind]
        lines.append(", ".join(f"{status}: {count}" for status, count in sorted(counts.items())) or "Записей пока нет.")
        for row in rows.values():
            if row["status"] in QUEUE_STATUSES:
                name = row.get("author") or row.get("name") or row["id"]
                lines.extend(["", f"- {name} — {row['status']}", f"  {row['url']}"])
                detail = row.get("decision_reason") or row.get("reason") or row["result_evidence"]
                if detail:
                    lines.append(f"  {detail}")
    if not summary["account_confirmed"]:
        lines.extend(["", "Профиль владельца и сведения о профессиональной деятельности требуют подтверждения."])
    return "\n".join(lines) + "\n"


def load_payload(path):
    if path == "-":
        payload = json.load(sys.stdin)
    else:
        with Path(path).open(encoding="utf-8") as file:
            payload = json.load(file)
    return payload if isinstance(payload, list) else [payload]


def queue_row(kind, row):
    if kind == "contact":
        return row
    result = dict(row)
    result["languages"] = json.loads(row["languages"]) if row["languages"] else []
    result["drafts"] = json.loads(row["drafts"]) if row["drafts"] else {}
    # Keep the older JSON interface usable for existing scripts while the CSV is generalized.
    for language in ("en", "es"):
        result[f"draft_{language}"] = result["drafts"].get(language, "")
    return result


def profile_listing(root, registry):
    if registry is None:
        config = get_config(root)
        return {"active_profile": config.get("profile_id"), "profiles": [{
            "id": config.get("profile_id"), "name": config.get("profile_name") or config.get("account", {}).get("name"),
            "data_dir": str(root), "account_confirmed": config.get("account", {}).get("confirmed", False),
            "execution_mode": config["execution_mode"],
            "browser": config["browser"],
        }]}
    profiles = []
    for identifier, profile in registry["profiles"].items():
        data_dir, config = resolve_profile(root, registry, identifier)
        profiles.append({"id": identifier, "name": config.get("profile_name") or profile.get("name"),
                         "data_dir": str(data_dir), "account_confirmed": config.get("account", {}).get("confirmed", False),
                         "repost_languages": config["repost_languages"], "outreach_languages": config["outreach_languages"],
                         "execution_mode": config["execution_mode"], "browser": config["browser"]})
    return {"active_profile": registry["active_profile"], "profiles": profiles}


def create_profile(root, identifier, template_name, profile_name):
    if not PROFILE_ID.fullmatch(identifier):
        raise ValueError("ID профиля должен содержать латинские буквы в нижнем регистре, цифры и дефисы.")
    with registry_locked(root):
        registry = get_registry(root)
        if registry is None:
            if (root / "config.json").exists():
                raise ValueError("Эта папка содержит старый одиночный профиль. Выберите новую общую папку.")
            registry = {"active_profile": identifier, "profiles": {}}
        if identifier in registry["profiles"]:
            raise ValueError(f"Профиль {identifier} уже существует.")
        data_dir = root / "profiles" / identifier
        if data_dir.exists():
            raise ValueError(f"Папка {data_dir} уже существует. Проверьте прежнюю незавершённую настройку.")

        template = PROFILE_TEMPLATES[template_name]
        config = validate_config({
            "profile_id": identifier,
            "profile_name": profile_name or identifier,
            "industry": template["industry"],
            "execution_mode": "approval",
            "browser": "auto",
            "account": {"name": "", "profile_url": "", "organization": "", "role": "", "home_region": "", "confirmed": False},
            "goals": ["Professional networking", "Share relevant professional knowledge"],
            "colleagues": [],
            "topics": template["topics"],
            "target_roles": template["target_roles"],
            "target_region": "",
            "priority_countries": [],
            "repost_languages": template["repost_languages"],
            "outreach_languages": template["outreach_languages"],
            "repost_layout": "bilingual",
            "timezone": "UTC",
            "invite_note_max_chars": 200,
            "daily_invite_limit": None,
            "weekly_invite_limit": None,
            "project_context": [],
        })
        data_dir.mkdir(parents=True)
        atomic_write(data_dir / "config.json", json.dumps(config, ensure_ascii=False, indent=2) + "\n")
        atomic_write(data_dir / "voice.md", "# Author voice\n\nAdd the owner's verified professional background, preferred tone, and approved writing examples.\n")
        atomic_write(data_dir / "guidance.md", "# Professional guidance\n\n" + template["guidance"] + "\n")
        for kind in FIELDS:
            write_table(data_dir, kind, {})
        registry["profiles"][identifier] = {"name": config["profile_name"], "path": f"profiles/{identifier}"}
        atomic_write(root / "profiles.json", json.dumps(registry, ensure_ascii=False, indent=2) + "\n")
        return profile_listing(root, registry)


def configure_profile(config, payload, tables):
    if not isinstance(payload, dict) or set(payload) - (set(config) - {"profile_id", "execution_mode", "browser", "linkedin_api"}):
        raise ValueError("Используйте поля config.json; ID, режим, подключение и API меняются отдельно.")
    updated = dict(config)
    updated.update(payload)
    previous_account = config.get("account", {})
    account_update = payload.get("account", {})
    if not isinstance(account_update, dict) or set(account_update) - set(previous_account):
        raise ValueError("Некорректные поля account.")
    if any(value is not None and not isinstance(value, str) for key, value in account_update.items() if key != "confirmed"):
        raise ValueError("Имя, URL, должность и другие текстовые поля аккаунта должны быть строками.")
    for key in ("goals", "topics", "target_roles", "priority_countries", "project_context"):
        if key in payload and (not isinstance(payload[key], list) or not all(isinstance(value, str) for value in payload[key])):
            raise ValueError(f"{key}: нужен список строк.")
    if "colleagues" in payload and not isinstance(payload["colleagues"], list):
        raise ValueError("colleagues: нужен список проверенных профессиональных профилей.")
    for key in ("profile_name", "industry", "target_region", "timezone", "repost_layout"):
        if key in payload and not isinstance(payload[key], str):
            raise ValueError(f"{key}: нужна строка.")
    account = {**previous_account, **account_update}
    old_url = previous_account.get("profile_url")
    new_url = account.get("profile_url")
    if new_url:
        new_url = identity("contact", new_url)[1]
        account["profile_url"] = new_url
    if old_url and identity("contact", old_url)[1] != new_url and any(tables.values()):
        raise ValueError("Для другого LinkedIn-аккаунта создайте отдельный профиль. История уже содержит записи.")
    if old_url != new_url and "confirmed" not in account_update:
        account["confirmed"] = False
    if type(account.get("confirmed")) is not bool or (account["confirmed"] and not (new_url and account.get("name"))):
        raise ValueError("Для подтверждённого аккаунта укажите имя и проверенный URL профиля.")
    updated["account"] = account
    return validate_config(updated)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data-dir", help="Общая папка linkedin-agent-data")
    parser.add_argument("--profile", help="Профиль для этой команды; не меняет активный профиль")
    subparsers = parser.add_subparsers(dest="command", required=True)
    for command in ("init", "status", "profiles", "mode", "connection", "plan-actions"):
        subparsers.add_parser(command)
    create = subparsers.add_parser("create-profile", help="Создать новый отдельный профиль")
    create.add_argument("identifier")
    create.add_argument("--template", choices=PROFILE_TEMPLATES, default="general")
    create.add_argument("--name", default="")
    configure = subparsers.add_parser("configure-profile", help="Обновить настройки профиля из JSON")
    configure.add_argument("--file", required=True, help="JSON-файл или - для stdin")
    use_profile = subparsers.add_parser("use-profile")
    use_profile.add_argument("name", help="ID профиля, который станет активным")
    set_mode = subparsers.add_parser("set-mode")
    set_mode.add_argument("mode", choices=EXECUTION_MODES)
    set_connection = subparsers.add_parser("set-connection")
    set_connection.add_argument("browser", choices=BROWSER_PREFERENCES)
    queue = subparsers.add_parser("queue")
    queue.add_argument("--kind", choices=("post", "contact", "all"), default="all")
    record = subparsers.add_parser("record")
    record.add_argument("kind", choices=FIELDS)
    record.add_argument("--file", required=True, help="JSON-файл или - для stdin")
    mark = subparsers.add_parser("mark")
    mark.add_argument("kind", choices=FIELDS)
    mark.add_argument("--url", required=True)
    mark.add_argument("--status", required=True)
    mark.add_argument("--evidence", required=True)
    mark.add_argument("--at", help="now, unknown или ISO 8601 со сдвигом; по умолчанию now")
    mark.add_argument("--result-url", default="")
    mark.add_argument("--reconcile", action="store_true", help="Сверить результат прерванного резервирования по фактическим данным")
    begin = subparsers.add_parser("begin-action", help="Зарезервировать действие для браузера или подключённого инструмента")
    begin.add_argument("kind", choices=FIELDS)
    begin.add_argument("--url", required=True)
    begin.add_argument("--account-url", required=True, help="Проверенный аккаунт исполнителя")
    begin.add_argument("--evidence", required=True, help="Подтверждённое основание выполнения")
    begin.add_argument("--transport", choices=("native", "playwright", "partner"), help="Способ выполнения действия")
    begin.add_argument("--expect-mode", choices=EXECUTION_MODES, help="Остановить цикл, если режим изменился")
    check = subparsers.add_parser("check-action", help="Проверить резервирование перед финальным нажатием")
    check.add_argument("kind", choices=FIELDS)
    check.add_argument("--url", required=True)
    check.add_argument("--reservation-id", required=True)
    check.add_argument("--account-url", required=True)
    check.add_argument("--expect-mode", choices=EXECUTION_MODES, required=True)
    finish = subparsers.add_parser("finish-action", help="Зафиксировать результат зарезервированного действия")
    finish.add_argument("kind", choices=FIELDS)
    finish.add_argument("--url", required=True)
    finish.add_argument("--reservation-id", required=True)
    finish.add_argument("--outcome", choices=("published", "sent", "not_sent", "unknown"), required=True)
    finish.add_argument("--evidence", required=True)
    finish.add_argument("--at", help="now, unknown или ISO 8601 со сдвигом")
    finish.add_argument("--result-url", default="")
    execute = subparsers.add_parser("execute", help="Выполнить действие через официальный LinkedIn API")
    execute.add_argument("kind", choices=FIELDS)
    execute.add_argument("--url", required=True)
    execute.add_argument("--expect-mode", choices=EXECUTION_MODES, help="Остановить цикл, если режим изменился")
    execute.add_argument("--live", action="store_true", help="Выполнить запрос; без флага только проверка запроса")
    sync = subparsers.add_parser("sync-contact", help="Сверить состояние приглашения через Invitations API")
    sync.add_argument("--url", required=True)
    diagnose = subparsers.add_parser("diagnose", help="Диагностика приглашений без отправки и изменения журнала")
    diagnose.add_argument("--client", choices=("codex", "claude-code", "gemini", "antigravity", "unknown"),
                          default="unknown")
    diagnose.add_argument("--chrome", choices=BROWSER_OBSERVATIONS, default="unknown")
    diagnose.add_argument("--playwright", choices=BROWSER_OBSERVATIONS, default="unknown")
    diagnose.add_argument("--attempt", choices=("unknown", "not_attempted", "attempted", "rejected"),
                          default="unknown")
    diagnose.add_argument("--stop", choices=STOP_REASONS, default="unknown")
    report = subparsers.add_parser("report")
    report.add_argument("--save", action="store_true")
    args = parser.parse_args()
    if args.command == "create-profile":
        installation = Path(__file__).resolve().parents[1] / "local-installation.json"
        if args.data_dir or os.environ.get("LINKEDIN_AGENT_HOME") or installation.is_file():
            root = locate_data_dir(args.data_dir)
        else:
            root = Path(__file__).resolve().parents[2] / "linkedin-agent-data"
        print(json.dumps(create_profile(root, args.identifier, args.template, args.name), ensure_ascii=False, indent=2))
        return
    root = locate_data_dir(args.data_dir)
    if args.command == "use-profile":
        with registry_locked(root):
            registry = get_registry(root)
            if registry is None:
                raise ValueError("Для use-profile нужна общая папка с profiles.json.")
            resolve_profile(root, registry, args.name)
            previous = registry["active_profile"]
            registry["active_profile"] = args.name
            listing = profile_listing(root, registry)
            if previous != args.name:
                atomic_write(root / "profiles.json", json.dumps(registry, ensure_ascii=False, indent=2) + "\n")
            print(json.dumps(listing, ensure_ascii=False, indent=2))
        return
    registry = get_registry(root)
    if args.command == "profiles":
        print(json.dumps(profile_listing(root, registry), ensure_ascii=False, indent=2))
        return
    data_dir, config = resolve_profile(root, registry, args.profile)
    if args.command == "diagnose":
        result = diagnose_invitations(config, read_table(data_dir, "contact"), args)
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return

    with locked(data_dir):
        # Another AI may have changed the mode while this command waited for the journal lock.
        config = get_config(data_dir)
        expected_mode = getattr(args, "expect_mode", None)
        if expected_mode and config["execution_mode"] != expected_mode:
            raise ValueError("Режим профиля изменился. Текущий цикл остановлен.")
        tables = {kind: read_table(data_dir, kind) for kind in FIELDS}
        if args.command == "configure-profile":
            payload = json.load(sys.stdin) if args.file == "-" else json.loads(Path(args.file).read_text(encoding="utf-8"))
            config = configure_profile(config, payload, tables)
            atomic_write(data_dir / "config.json", json.dumps(config, ensure_ascii=False, indent=2) + "\n")
            result = {"result": "configured", "account_confirmed": config["account"]["confirmed"]}
        elif args.command == "init":
            for kind, table in tables.items():
                if table_needs_init(data_dir, kind):
                    write_table(data_dir, kind, table)
            result = {"data_dir": str(data_dir), "result": "ready"}
        elif args.command == "record":
            table = tables[args.kind]
            results = [update_row(args.kind, payload, table, config) for payload in load_payload(args.file)]
            if any(item["result"] in {"inserted", "updated"} for item in results):
                write_table(data_dir, args.kind, table)
            result = {"records": results}
        elif args.command == "mark":
            table = tables[args.kind]
            if not args.evidence.strip():
                raise ValueError("Нужно основание изменения статуса.")
            row = get_row(args.kind, args.url, tables)
            if row["reservation_id"] and not args.reconcile:
                raise ValueError("Используйте finish-action для текущего резервирования или mark --reconcile после фактической сверки.")
            outcome = change_status(args.kind, row, args.status, args.evidence.strip(),
                                    parse_moment(args.at or "now"), args.result_url, config,
                                    explicit_date=args.at is not None)
            if row["reservation_id"] and args.reconcile:
                row["reservation_id"] = ""
                row["updated_at"] = now()
                row["result_evidence"] = args.evidence.strip()
                outcome = "updated"
            if outcome == "updated":
                write_table(data_dir, args.kind, table)
            result = {"id": row["id"], "status": row["status"], "result": outcome}
        elif args.command in {"mode", "set-mode"}:
            previous = config["execution_mode"]
            if args.command == "set-mode" and config["execution_mode"] != args.mode:
                config["execution_mode"] = args.mode
                atomic_write(data_dir / "config.json", json.dumps(config, ensure_ascii=False, indent=2) + "\n")
            result = {"execution_mode": config["execution_mode"], "previous_mode": previous,
                      "account_name": config.get("account", {}).get("name")}
        elif args.command in {"connection", "set-connection"}:
            previous = config["browser"]
            if args.command == "set-connection" and previous != args.browser:
                config["browser"] = args.browser
                atomic_write(data_dir / "config.json", json.dumps(config, ensure_ascii=False, indent=2) + "\n")
            result = {"browser": config["browser"], "previous_browser": previous,
                      "account_name": config.get("account", {}).get("name")}
        elif args.command == "plan-actions":
            result = action_plan(tables, config)
        elif args.command == "begin-action":
            row = get_row(args.kind, args.url, tables)
            if not args.evidence.strip():
                raise ValueError("Нужно основание выполнения действия.")
            verify_browser_account(config, args.account_url)
            if args.transport in {"native", "playwright"} and config["browser"] == "manual":
                raise ValueError("Для работы агента в браузере выберите native, playwright или auto.")
            reservation_id = uuid4().hex if args.transport else ""
            reserve_action(args.kind, row, args.evidence.strip(), tables, config, data_dir,
                           args.transport or "partner", reservation_id)
            result = {"id": row["id"], "status": row["status"], "result": "reserved",
                      "execution_mode": config["execution_mode"], "reservation_id": reservation_id,
                      "action_transport": row["action_transport"], "text": action_text(args.kind, row),
                      "action": queue_row(args.kind, row)}
        elif args.command == "check-action":
            row = get_row(args.kind, args.url, tables)
            verify_browser_account(config, args.account_url)
            verify_reservation(row, args.reservation_id)
            if row["action_transport"] in {"native", "playwright"} and config["browser"] == "manual":
                raise ValueError("Владелец переключил профиль в ручной режим.")
            result = {"id": row["id"], "status": row["status"], "result": "ready",
                      "text": action_text(args.kind, row), "action_transport": row["action_transport"]}
        elif args.command == "finish-action":
            row = get_row(args.kind, args.url, tables)
            result = finish_action(args.kind, row, args, tables, config, data_dir)
        elif args.command == "execute":
            row = get_row(args.kind, args.url, tables)
            result = execute_action(args.kind, row, config, tables, data_dir, args.live)
        elif args.command == "sync-contact":
            row = get_row("contact", args.url, tables)
            result = sync_contact(row, config, tables, data_dir)
        elif args.command == "queue":
            result = {kind: [queue_row(kind, row) for row in tables[kind].values() if row["status"] in QUEUE_STATUSES]
                      for kind in FIELDS if args.kind in {kind, "all"}}
        elif args.command == "status":
            result = summarize(tables["post"], tables["contact"], config)
        else:
            content = make_report(tables["post"], tables["contact"], config)
            if args.save:
                stamp = datetime.now(ZoneInfo(config.get("timezone", "UTC"))).strftime("%Y-%m-%d_%H%M%S_%f")
                path = data_dir / "reports" / f"report-{stamp}.md"
                atomic_write(path, content)
                print(f"Сохранено: {path}", file=sys.stderr)
            print(content, end="")
            return
    if config.get("profile_id"):
        result["profile_id"] = config["profile_id"]
    print(json.dumps(result, ensure_ascii=False, indent=2))
    if result.get("result") in {"rejected", "unknown"}:
        sys.exit(1)


if __name__ == "__main__":
    try:
        main()
    except (ValueError, KeyError, OSError) as exc:
        print(f"Ошибка: {exc}", file=sys.stderr)
        sys.exit(1)
