#!/usr/bin/env python3
"""Check public releases without transmitting local data. Install only an explicitly selected tag."""

import argparse
import hashlib
import io
import json
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from urllib.request import Request, urlopen
from zipfile import BadZipFile, ZipFile

from state import atomic_write, locate_data_dir, registry_locked


SKILL = Path(__file__).resolve().parents[1]
REPO = "devbondry/linkedin-agent"
WEB = f"https://github.com/{REPO}"
API = f"https://api.github.com/repos/{REPO}/releases"
BUNDLE = "linkedin-agent-gemini.zip"
MAX_BYTES = 4 * 1024 * 1024


def number(version):
    if not re.fullmatch(r"(?:0|[1-9]\d*)\.(?:0|[1-9]\d*)\.(?:0|[1-9]\d*)", version):
        raise ValueError("Ожидается версия X.Y.Z.")
    return tuple(map(int, version.split(".")))


def installed_version(skill):
    parts = (skill / "SKILL.md").read_text(encoding="utf-8").split("---", 2)
    if len(parts) != 3:
        raise ValueError("В SKILL.md не найдены метаданные.")
    header = parts[1]
    match = re.search(r'^  version: "([0-9.]+)"$', header, re.MULTILINE)
    if not match:
        raise ValueError("В SKILL.md не найдена версия.")
    number(match[1])
    return match[1]


def fetch(url, timeout=4):
    request = Request(url, headers={"User-Agent": "LinkedIn-Agent", "Accept": "application/vnd.github+json"})
    with urlopen(request, timeout=timeout) as response:
        content = response.read(MAX_BYTES + 1)
    if len(content) > MAX_BYTES:
        raise ValueError("Ответ GitHub превышает допустимый размер.")
    return content


def newest(releases):
    versions = []
    for release in releases:
        tag = release.get("tag_name", "")
        if release.get("draft") or not tag.startswith("v"):
            continue
        try:
            versions.append(number(tag[1:]))
        except ValueError:
            continue
    if not versions:
        raise ValueError("Нет доступных релизов с номером vX.Y.Z.")
    return ".".join(map(str, max(versions)))


def check(current, enabled):
    result = {"current": current, "status": "disabled"}
    if not enabled:
        return result
    try:
        latest = newest(json.loads(fetch(API + "?per_page=100")))
    except (OSError, ValueError, TypeError, AttributeError) as exc:
        return {**result, "status": "unavailable", "reason": str(exc)}
    if number(latest) <= number(current):
        return {**result, "status": "current"}
    return {**result, "status": "available", "latest": latest, "url": f"{WEB}/releases/tag/v{latest}"}


def git_update(root, tag):
    def git(*args):
        return subprocess.check_output(["git", "-C", str(root), *args], text=True, timeout=60).strip()

    if git("remote", "get-url", "origin") not in {WEB, WEB + ".git", f"git@github.com:{REPO}.git"}:
        raise ValueError("Проверьте origin проекта перед обновлением.")
    if git("status", "--porcelain"):
        raise ValueError("Сохраните изменения проекта перед обновлением.")
    git("fetch", "--no-tags", "origin", f"refs/tags/{tag}")
    commit = git("rev-parse", "FETCH_HEAD^{commit}")
    if git("show", f"{commit}:VERSION") != tag[1:]:
        raise ValueError("Версия исходного кода не совпадает с релизом.")
    git("merge", "--ff-only", commit)


def bundle_update(skill, release, tag):
    asset = next((item for item in release["assets"] if item["name"] == BUNDLE), None)
    url = f"{WEB}/releases/download/{tag}/{BUNDLE}"
    if not asset or asset.get("browser_download_url") != url or not asset.get("digest"):
        raise ValueError("GitHub не предоставил проверяемый архив Skill.")
    content = fetch(url, timeout=20)
    if "sha256:" + hashlib.sha256(content).hexdigest() != asset["digest"]:
        raise ValueError("Контрольная сумма архива не совпадает.")
    with tempfile.TemporaryDirectory(dir=skill.parent) as temporary:
        stage = Path(temporary) / "stage"
        shutil.copytree(skill, stage, symlinks=True, ignore=shutil.ignore_patterns("__pycache__"))
        with ZipFile(io.BytesIO(content)) as archive:
            entries = archive.infolist()
            if sum(item.file_size for item in entries) > MAX_BYTES:
                raise ValueError("Слишком большой архив.")
            for item in entries:
                name = item.filename
                if name != "SKILL.md" and not re.fullmatch(r"(?:references/[\w-]+\.md|scripts/[\w-]+\.py)", name):
                    raise ValueError("Недопустимый путь в архиве Skill.")
                target = stage / name
                if target.is_symlink() or target.parent.is_symlink():
                    raise ValueError("Символические ссылки в папке Skill требуют ручной проверки.")
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes(archive.read(item))
            required = {"SKILL.md", "scripts/state.py", "scripts/updates.py", "scripts/linkedin_api.py"}
            if not required.issubset(archive.namelist()) or installed_version(stage) != tag[1:]:
                raise ValueError("Архив не соответствует выбранному выпуску.")
        previous = Path(temporary) / "previous"
        skill.rename(previous)
        try:
            stage.rename(skill)
        except OSError:
            previous.rename(skill)
            raise


def install(version, data):
    tag = "v" + version
    release = json.loads(fetch(f"{API}/tags/{tag}"))
    if release.get("draft") or release.get("tag_name") != tag:
        raise ValueError("Подтверждённый выпуск недоступен.")
    pointer = SKILL / "local-installation.json"
    root = Path(json.loads(pointer.read_text(encoding="utf-8"))["project_dir"]) if pointer.exists() else SKILL.parent
    skill = root / "linkedin-agent"
    if not (skill / "scripts/setup.py").is_file():
        raise ValueError("Для этой установки импортируйте архив Skill через интерфейс клиента.")
    with registry_locked(data):
        if number(version) <= number(installed_version(skill)):
            raise ValueError("Выбранная версия уже установлена или устарела.")
        if (root / ".git").exists():
            git_update(root, tag)
        else:
            bundle_update(skill, release, tag)
            if (root / "VERSION").is_file():
                atomic_write(root / "VERSION", version + "\n")
        if installed_version(skill) != version:
            raise ValueError("Проверьте версию установленного Skill.")
        subprocess.run([sys.executable, str(skill / "scripts/setup.py"), "--refresh"],
                       cwd=root, check=True, stdout=sys.stderr)
        if installed_version(SKILL) != version:
            raise ValueError("Проверьте активную копию Skill в клиенте.")
    return {"status": "installed", "current": version}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data-dir", help="Общая локальная папка linkedin-agent-data")
    parser.add_argument("command", choices=("check", "on", "off", "install"))
    parser.add_argument("version", nargs="?", help="Версия X.Y.Z для подтверждённого обновления")
    args = parser.parse_args()
    if (args.command == "install") != bool(args.version):
        parser.error("Укажите точную версию только для install.")
    current = installed_version(SKILL)
    try:
        data = locate_data_dir(args.data_dir)
    except ValueError:
        if args.command != "check":
            raise
        data = None
    if args.command == "check":
        settings = data / "updates.json" if data else None
        enabled = True
        if settings and settings.is_file():
            enabled = json.loads(settings.read_text(encoding="utf-8"))["enabled"]
            if type(enabled) is not bool:
                raise ValueError("В updates.json ожидается логическое значение enabled.")
        result = check(current, enabled)
    elif args.command == "install":
        number(args.version)
        result = install(args.version, data)
    else:
        enabled = args.command == "on"
        atomic_write(data / "updates.json", json.dumps({"enabled": enabled}) + "\n")
        result = {"current": current, "enabled": enabled}
    print(json.dumps(result, ensure_ascii=False))


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, KeyError, TypeError, IndexError, BadZipFile, subprocess.SubprocessError) as exc:
        print(json.dumps({"status": "error", "reason": str(exc)}, ensure_ascii=False))
        sys.exit(1)
