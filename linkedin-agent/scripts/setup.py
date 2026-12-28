#!/usr/bin/env python3
"""Install the project-local skill, initialize personal memory and package the Gemini archive."""

import argparse
import hashlib
import json
import os
import shutil
import sys
import tempfile
import zipfile
from pathlib import Path

if sys.version_info < (3, 11):
    sys.exit("LinkedIn Agent requires Python 3.11+. Run this script with python3.11 or newer.")

import tomllib

from state import PROFILE_TEMPLATES, create_profile
from updates import installed_version


SKILL_NAME = "linkedin-agent"
SKILL = Path(__file__).resolve().parents[1]
ROOT = SKILL.parent
SERVER_NAME = "linkedin-playwright"
SERVER_ARGS = ["-y", "@playwright/mcp@0.0.88", "--extension"]
SKILL_LINKS = (ROOT / ".agents" / "skills" / SKILL_NAME,
               ROOT / ".claude" / "skills" / SKILL_NAME)
JSON_CONFIGS = (ROOT / ".mcp.json", ROOT / ".agents" / "mcp_config.json",
                ROOT / ".gemini" / "settings.json")
CODEX_CONFIG = ROOT / ".codex" / "config.toml"
ARCHIVE = ROOT / "linkedin-agent-gemini.zip"
STARTER_ARCHIVE = ROOT / "linkedin-agent-gemini-starter.zip"
DATA = ROOT / "linkedin-agent-data"
COPY_MANIFEST = ".linkedin-agent-install.json"
LOCAL_INSTALLATION = SKILL / "local-installation.json"
PERSONAL_SKILLS = {
    "shared": Path.home() / ".agents" / "skills" / SKILL_NAME,
    "claude": Path.home() / ".claude" / "skills" / SKILL_NAME,
}
ANTIGRAVITY_PERSONAL = Path.home() / ".gemini" / "config" / "skills" / SKILL_NAME
ANTIGRAVITY_MANIFEST = Path.home() / ".gemini" / "config" / "skills.json"


def atomic_write(path, text):
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent, delete=False) as file:
            temporary = Path(file.name)
            file.write(text)
        os.replace(temporary, path)
    finally:
        if temporary is not None and temporary.exists():
            temporary.unlink()


def skill_files():
    return [SKILL / "SKILL.md", *sorted((SKILL / "references").glob("*.md")),
            SKILL / "scripts" / "state.py", SKILL / "scripts" / "linkedin_api.py",
            SKILL / "scripts" / "updates.py"]


def file_hash(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def copy_skill(path):
    manifest_path = path / COPY_MANIFEST
    previous = json.loads(manifest_path.read_text(encoding="utf-8")) if manifest_path.is_file() else {}
    files = {file.relative_to(SKILL).as_posix(): file for file in skill_files()}
    if LOCAL_INSTALLATION.is_file():
        files[LOCAL_INSTALLATION.name] = LOCAL_INSTALLATION
    for relative, source in files.items():
        target = path / relative
        if target.exists() and file_hash(target) not in {file_hash(source), previous.get(relative)}:
            raise ValueError(f"Сохранён изменённый вручную файл {target}. Разрешите конфликт перед обновлением.")
    for relative, source in files.items():
        target = path / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(source, target)
    atomic_write(manifest_path, json.dumps({relative: file_hash(source) for relative, source in files.items()}, indent=2) + "\n")
    return "copied"


def link_skill(path):
    if path.is_symlink() or path.exists():
        if path.resolve() == SKILL:
            return "already installed"
        if (path / COPY_MANIFEST).is_file() and not path.is_symlink():
            previous_installation = path / LOCAL_INSTALLATION.name
            if previous_installation.is_file():
                previous = json.loads(previous_installation.read_text(encoding="utf-8"))
                if Path(previous["project_dir"]).resolve() != ROOT:
                    raise ValueError(f"Skill по адресу {path} связан с другим проектом; существующая установка сохранена.")
            return copy_skill(path)
        raise ValueError(f"Существует другой Skill по адресу {path}; он сохранён.")
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        path.symlink_to(os.path.relpath(SKILL, path.parent.resolve()), target_is_directory=True)
    except OSError:
        if os.name != "nt":
            raise
        return copy_skill(path)
    return "installed"


def configure_json(path, command, server_args):
    config = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
    if not isinstance(config, dict):
        raise ValueError(f"В {path} ожидается JSON-объект")
    servers = config.setdefault("mcpServers", {})
    if not isinstance(servers, dict):
        raise ValueError(f"В {path} ожидается объект mcpServers")
    new = {"command": command, "args": server_args}
    if SERVER_NAME in servers:
        if servers[SERVER_NAME] == new:
            return "already configured"
        raise ValueError(f"Запись {SERVER_NAME} в {path} уже существует с другими параметрами.")
    servers[SERVER_NAME] = new
    atomic_write(path, json.dumps(config, ensure_ascii=False, indent=2) + "\n")
    return "configured"


def configure_codex(path, command, server_args):
    original = path.read_text(encoding="utf-8") if path.exists() else ""
    config = tomllib.loads(original)
    if SERVER_NAME in config.get("mcp_servers", {}):
        entry = config["mcp_servers"][SERVER_NAME]
        if entry.get("command") == command and entry.get("args") == server_args:
            return "already configured"
        raise ValueError(f"Запись {SERVER_NAME} в {path} уже существует с другими параметрами.")
    extra = f"[mcp_servers.{SERVER_NAME}]\ncommand = {json.dumps(command)}\nargs = {json.dumps(server_args)}\n"
    updated = (original.rstrip() + "\n\n" if original.strip() else "") + extra
    tomllib.loads(updated)
    atomic_write(path, updated)
    return "configured"


def configure_antigravity_personal(path):
    manifest = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
    if not isinstance(manifest, dict):
        raise ValueError(f"В {path} ожидается JSON-объект")
    entries = manifest.setdefault("entries", [])
    if not isinstance(entries, list):
        raise ValueError(f"В {path} ожидается массив entries")
    entry = {"path": str(SKILL)}
    if entry not in entries:
        entries.append(entry)
        atomic_write(path, json.dumps(manifest, ensure_ascii=False, indent=2) + "\n")
    if ANTIGRAVITY_PERSONAL.is_symlink() and ANTIGRAVITY_PERSONAL.resolve() == SKILL:
        ANTIGRAVITY_PERSONAL.unlink()
    return "configured"


def pack_gemini():
    files = skill_files()
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(dir=ROOT, delete=False) as file:
            temporary = Path(file.name)
        with zipfile.ZipFile(temporary, "w", zipfile.ZIP_DEFLATED) as archive:
            for file in files:
                archive.write(file, file.relative_to(SKILL))
        with zipfile.ZipFile(temporary) as archive:
            if archive.testzip() is not None or "SKILL.md" not in archive.namelist():
                raise ValueError("Gemini Skill archive validation failed")
        os.replace(temporary, ARCHIVE)
    finally:
        if temporary is not None and temporary.exists():
            temporary.unlink()
    return "packaged"


def pack_gemini_starter():
    with tempfile.TemporaryDirectory(dir=ROOT) as directory:
        temporary = Path(directory)
        starter_data = temporary / "linkedin-agent-data"
        create_profile(starter_data, "personal", "general", "Personal profile")
        archive_path = temporary / STARTER_ARCHIVE.name
        with zipfile.ZipFile(archive_path, "w", zipfile.ZIP_DEFLATED) as archive:
            for file in skill_files():
                archive.write(file, (Path(SKILL_NAME) / file.relative_to(SKILL)).as_posix())
            for file in sorted(starter_data.rglob("*")):
                if file.is_file() and not file.name.endswith(".lock"):
                    archive.write(file, file.relative_to(temporary).as_posix())
            archive.writestr("START-HERE.md", "# Gemini Desktop / Gemini Apps\n\n"
                             "Import the `linkedin-agent` folder as one skill. Attach the sibling "
                             "`linkedin-agent-data` folder to a local task. Ask Gemini to use the skill "
                             "and set up your LinkedIn profile.\n\n"
                             "Импортируйте папку `linkedin-agent` через Skills, подключите соседнюю "
                             "папку `linkedin-agent-data` к локальной задаче и попросите Gemini настроить ваш профиль.\n")
        with zipfile.ZipFile(archive_path) as archive:
            if archive.testzip() is not None:
                raise ValueError("Gemini starter archive validation failed")
        os.replace(archive_path, STARTER_ARCHIVE)
    return "packaged"


def check():
    print(f"LinkedIn Agent: {installed_version(SKILL)}")
    for path in SKILL_LINKS:
        installed = path.resolve() == SKILL or (path / COPY_MANIFEST).is_file()
        print(f"{path.relative_to(ROOT)}: {'installed' if installed else 'missing'}")
    for client, path in PERSONAL_SKILLS.items():
        pointer = path / LOCAL_INSTALLATION.name
        installed = path.resolve() == SKILL or (pointer.is_file() and Path(json.loads(pointer.read_text(encoding="utf-8"))["project_dir"]).resolve() == ROOT)
        print(f"Personal Skill ({client}): {'installed' if installed else 'optional, missing'}")
    for path in (*JSON_CONFIGS, CODEX_CONFIG):
        if not path.exists():
            print(f"{path.relative_to(ROOT)}: optional MCP missing")
            continue
        if path.suffix == ".toml":
            entry = tomllib.loads(path.read_text(encoding="utf-8")).get("mcp_servers", {}).get(SERVER_NAME)
        else:
            entry = json.loads(path.read_text(encoding="utf-8")).get("mcpServers", {}).get(SERVER_NAME)
        print(f"{path.relative_to(ROOT)}: {'MCP configured' if entry and entry.get('args', [])[:len(SERVER_ARGS)] == SERVER_ARGS else 'MCP missing or customised'}")
    print(f"{ARCHIVE.name}: {'packaged' if ARCHIVE.is_file() else 'missing'}")
    print(f"{STARTER_ARCHIVE.name}: {'packaged' if STARTER_ARCHIVE.is_file() else 'missing'}")
    manifest = json.loads(ANTIGRAVITY_MANIFEST.read_text(encoding="utf-8")) if ANTIGRAVITY_MANIFEST.exists() else {}
    registered = {"path": str(SKILL)} in manifest.get("entries", []) or ANTIGRAVITY_PERSONAL.resolve() == SKILL
    print(f"Antigravity personal Skill: {'installed' if registered else 'optional, missing'}")
    print(f"Local profile data: {'initialized' if (DATA / 'profiles.json').is_file() else 'missing'}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--playwright", action="store_true", help="Добавить резервный Playwright MCP в проектные конфигурации")
    parser.add_argument("--chrome-profile", help="Имя каталога отдельного Chrome-профиля, например Profile 1")
    parser.add_argument("--template", choices=PROFILE_TEMPLATES, default="general", help="Шаблон первого профиля")
    parser.add_argument("--profile-id", default="personal", help="ID первого профиля")
    parser.add_argument("--personal", nargs="?", const="all", choices=("all", *PERSONAL_SKILLS),
                        help="Зарегистрировать личный Skill для Codex, Gemini CLI и Antigravity (shared), Claude Code (claude) либо всех локальных клиентов")
    parser.add_argument("--pack-only", action="store_true", help="Подготовить только ZIP для Gemini Desktop")
    parser.add_argument("--antigravity-personal", action="store_true", help="Добавить Skill в персональные навыки Antigravity")
    parser.add_argument("--check", action="store_true", help="Проверить проектные пути без изменений")
    parser.add_argument("--refresh", action="store_true", help="Обновить архивы и установленные копии Skill без изменения профилей")
    args = parser.parse_args()
    if args.chrome_profile and not args.playwright:
        parser.error("--chrome-profile requires --playwright")
    if args.check:
        check()
        return

    print(f"{ARCHIVE.name}: {pack_gemini()}")
    print(f"{STARTER_ARCHIVE.name}: {pack_gemini_starter()}")
    if args.pack_only:
        return
    if args.refresh:
        for path in (*SKILL_LINKS, *PERSONAL_SKILLS.values()):
            if not path.is_symlink() and (path / COPY_MANIFEST).is_file():
                pointer = path / LOCAL_INSTALLATION.name
                if path in PERSONAL_SKILLS.values() and (not pointer.is_file() or
                        Path(json.loads(pointer.read_text(encoding="utf-8"))["project_dir"]).resolve() != ROOT):
                    continue
                print(f"{path}: {link_skill(path)}")
        return
    if not (DATA / "profiles.json").exists():
        create_profile(DATA, args.profile_id, args.template, args.profile_id)
        print(f"Local profile {args.profile_id}: initialized")
    if args.personal:
        atomic_write(LOCAL_INSTALLATION, json.dumps({"project_dir": str(ROOT), "data_dir": str(DATA),
                                                   "python": sys.executable}, ensure_ascii=False, indent=2) + "\n")
        paths = PERSONAL_SKILLS.values() if args.personal == "all" else (PERSONAL_SKILLS[args.personal],)
    else:
        paths = SKILL_LINKS
    operations = [(path, lambda path=path: link_skill(path)) for path in paths]
    if args.antigravity_personal:
        operations.append((ANTIGRAVITY_MANIFEST, lambda: configure_antigravity_personal(ANTIGRAVITY_MANIFEST)))
    if args.playwright:
        command = shutil.which("npx")
        if not command:
            parser.error("Playwright MCP requires Node.js and npx. Install Node.js 20+ and rerun setup.py --playwright.")
        server_args = SERVER_ARGS + (["--profile-dir-name", args.chrome_profile] if args.chrome_profile else [])
        operations.extend((path, lambda path=path: configure_json(path, command, server_args)) for path in JSON_CONFIGS)
        operations.append((CODEX_CONFIG, lambda: configure_codex(CODEX_CONFIG, command, server_args)))

    problems = False
    for path, operation in operations:
        label = path.relative_to(ROOT) if path.is_relative_to(ROOT) else path
        try:
            print(f"{label}: {operation()}")
        except (OSError, ValueError) as error:
            print(f"{label}: {error}", file=sys.stderr)
            problems = True
    if problems:
        sys.exit(1)


if __name__ == "__main__":
    main()
