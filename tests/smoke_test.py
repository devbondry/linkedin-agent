#!/usr/bin/env python3
"""Exercise clean installation and local state without any LinkedIn or browser calls."""

import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from zipfile import ZipFile

if sys.version_info < (3, 11):
    sys.exit("Use Python 3.11 or newer to run this test.")


SOURCE = Path(__file__).resolve().parents[1]
ACCOUNT = "https://www.linkedin.com/in/example-owner/"
CONTACT = {
    "url": "https://www.linkedin.com/in/example-contact/",
    "name": "Example Contact",
    "role": "Software Engineer",
    "organization": "Example Organization",
    "language": "en",
    "source_url": "https://www.linkedin.com/in/example-contact/",
    "source_evidence": "Synthetic local fixture",
    "reason": "Professional relevance for test",
    "connection_state": "not_connected",
    "note": "Hi Example, I am testing a professional networking workflow.",
    "status": "draft",
}
POST = {
    "url": "https://www.linkedin.com/feed/update/urn:li:activity:123/",
    "author": "Example Author",
    "visibility": "public",
    "category": "opinion",
    "topic": "Software engineering",
    "source_evidence": "Synthetic local fixture",
    "decision_reason": "Test relevance",
    "languages": ["en", "ru"],
    "drafts": {"en": "Example professional comment.", "ru": "Пример профессионального комментария."},
    "status": "draft",
}


def main():
    with tempfile.TemporaryDirectory(prefix="linkedin-agent-smoke-") as temporary:
        project = Path(temporary) / "project"
        shutil.copytree(SOURCE / "linkedin-agent", project / "linkedin-agent",
                        ignore=shutil.ignore_patterns("__pycache__"))
        setup = project / "linkedin-agent/scripts/setup.py"
        state_script = project / "linkedin-agent/scripts/state.py"
        fake_home = Path(temporary) / "home"
        fake_home.mkdir()
        env = {**os.environ, "HOME": str(fake_home), "USERPROFILE": str(fake_home)}
        env.pop("LINKEDIN_AGENT_HOME", None)

        def run(script, *args, data=None, success=True, cwd=project):
            process = subprocess.run(
                [sys.executable, str(script), *args], cwd=cwd, env=env,
                input=json.dumps(data) if data is not None else None,
                text=True, capture_output=True,
            )
            assert (process.returncode == 0) == success, (
                args, process.returncode, process.stdout, process.stderr
            )
            return process.stdout

        def state(*args, data=None, success=True):
            output = run(state_script, *args, data=data, success=success)
            if success:
                return json.loads(output)
            return None

        data_dir = project / "linkedin-agent-data"
        run(setup, "--template", "it", "--profile-id", "it")
        update_script = project / "linkedin-agent/scripts/updates.py"
        assert json.loads(run(update_script, "off"))["enabled"] is False
        assert json.loads(run(update_script, "check"))["status"] == "disabled"
        assert json.loads(run(update_script, "on"))["enabled"] is True
        assert state("profiles")["active_profile"] == "it"
        assert not state("--profile", "it", "status")["account_confirmed"]
        state("--profile", "it", "configure-profile", "--file", "-", data={
            "account": {"name": "Example Tester", "profile_url": ACCOUNT, "confirmed": True},
            "repost_languages": ["en", "ru"],
            "outreach_languages": ["en"],
        })
        state("--profile", "it", "record", "contact", "--file", "-", data=CONTACT)
        state("--profile", "it", "record", "post", "--file", "-", data=POST)
        assert all(not action["browser_ready"] for action in state("--profile", "it", "plan-actions")["actions"])
        diagnostic = state("--profile", "it", "diagnose")
        assert diagnostic["queue"]["total"] == 1 and diagnostic["queue"]["browser_ready"] == 0
        assert diagnostic["observed_in_chat"]["attempt"] == "unknown"
        assert not diagnostic["invitations_api"]["configured"]
        assert "согласован" in next(iter(diagnostic["queue"]["browser_reasons"]))

        state("--profile", "it", "mark", "contact", "--url", CONTACT["url"],
              "--status", "approved", "--evidence", "Synthetic approval")
        files = {p: p.read_bytes() for p in data_dir.rglob("*") if p.is_file()}
        diagnostic = state("--profile", "it", "diagnose", "--client", "codex", "--chrome", "available",
                           "--playwright", "unavailable", "--stop", "platform_policy", "--attempt", "not_attempted")
        assert diagnostic["queue"]["browser_ready"] == 1 and diagnostic["queue"]["api_ready"] == 0
        assert diagnostic["journal"]["statuses"] == {"approved": 1}
        assert "разрешения LinkedIn" in diagnostic["findings"][0]
        output = json.dumps(diagnostic, ensure_ascii=False)
        for private in (ACCOUNT, CONTACT["url"], CONTACT["name"], CONTACT["note"], "Synthetic approval"):
            assert private not in output
        assert files == {p: p.read_bytes() for p in data_dir.rglob("*") if p.is_file()}
        reservation = state("--profile", "it", "begin-action", "contact", "--url", CONTACT["url"],
                            "--account-url", ACCOUNT, "--transport", "native", "--expect-mode", "approval",
                            "--evidence", "Synthetic local action")
        assert reservation["text"] == CONTACT["note"]
        diagnostic = state("--profile", "it", "diagnose")
        assert diagnostic["journal"]["active_reservations"] == 1
        assert diagnostic["journal"]["statuses"] == {"unknown": 1}
        assert diagnostic["queue"]["browser_ready"] == 0
        assert diagnostic["observed_in_chat"]["attempt"] == "unknown"
        checked = state("--profile", "it", "check-action", "contact", "--url", CONTACT["url"],
                        "--reservation-id", reservation["reservation_id"], "--account-url", ACCOUNT,
                        "--expect-mode", "approval")
        assert checked["result"] == "ready"
        state("--profile", "it", "finish-action", "contact", "--url", CONTACT["url"],
              "--reservation-id", reservation["reservation_id"], "--outcome", "sent",
              "--evidence", "Synthetic result")
        state("--profile", "it", "begin-action", "contact", "--url", CONTACT["url"],
              "--account-url", ACCOUNT, "--transport", "native", "--expect-mode", "approval",
              "--evidence", "Duplicate test", success=False)

        state("--profile", "it", "set-mode", "automation")
        assert state("--profile", "it", "plan-actions")["actions"][0]["browser_ready"]
        reservation = state("--profile", "it", "begin-action", "post", "--url", POST["url"],
                            "--account-url", ACCOUNT, "--transport", "playwright", "--expect-mode", "automation",
                            "--evidence", "Synthetic local action")
        assert all(text in reservation["text"] for text in POST["drafts"].values())
        checked = state("--profile", "it", "check-action", "post", "--url", POST["url"],
                        "--reservation-id", reservation["reservation_id"], "--account-url", ACCOUNT,
                        "--expect-mode", "automation")
        assert checked["result"] == "ready"
        state("--profile", "it", "finish-action", "post", "--url", POST["url"],
              "--reservation-id", reservation["reservation_id"], "--outcome", "published",
              "--result-url", "https://www.linkedin.com/feed/update/urn:li:activity:456/",
              "--evidence", "Synthetic result")
        state("--profile", "it", "configure-profile", "--file", "-", data={
            "account": {"profile_url": "https://www.linkedin.com/in/other-owner/"}
        }, success=False)

        state("create-profile", "medical", "--template", "medical")
        state("use-profile", "medical")
        medical = state("--profile", "medical", "status")
        assert medical["posts"] == {} and medical["contacts"] == {}
        assert medical["execution_mode"] == "approval"
        assert state("--profile", "medical", "diagnose")["queue"]["total"] == 0
        assert state("--profile", "it", "diagnose")["journal"]["sent_with_date"] == 1
        it = state("--profile", "it", "status")
        assert it["confirmed_publications_today"] == 1 and it["confirmed_invitations_today"] == 1

        config = data_dir / "profiles/it/config.json"
        before = config.read_bytes()
        run(setup)
        assert config.read_bytes() == before and len(state("profiles")["profiles"]) == 2
        for folder in (".agents", ".claude"):
            assert (project / folder / "skills/linkedin-agent/SKILL.md").is_file()
        with ZipFile(project / "linkedin-agent-gemini.zip") as archive:
            assert archive.testzip() is None
            assert "SKILL.md" in archive.namelist() and "scripts/state.py" in archive.namelist()
            assert "scripts/updates.py" in archive.namelist() and "references/updates.md" in archive.namelist()
            assert "references/diagnostics.md" in archive.namelist()
            assert not any("linkedin-agent-data" in path for path in archive.namelist())
            assert "local-installation.json" not in archive.namelist()
        with ZipFile(project / "linkedin-agent-gemini-starter.zip") as archive:
            assert archive.testzip() is None
            assert "linkedin-agent/SKILL.md" in archive.namelist()
            assert "linkedin-agent-data/profiles.json" in archive.namelist()
            starter_config = json.loads(archive.read("linkedin-agent-data/profiles/personal/config.json"))
            assert starter_config["execution_mode"] == "approval"
            assert not starter_config["account"]["confirmed"]
            assert starter_config["account"]["profile_url"] == ""
            assert all(b"Example Contact" not in archive.read(path) for path in archive.namelist())
            assert not any("local-installation.json" in path for path in archive.namelist())

        run(setup, "--personal", "all")
        unrelated = Path(temporary) / "unrelated"
        unrelated.mkdir()
        for folder in (".agents", ".claude"):
            personal = fake_home / folder / "skills/linkedin-agent"
            assert (personal / "SKILL.md").is_file()
            assert (personal / "local-installation.json").is_file()
            listing = json.loads(run(personal / "scripts/state.py", "profiles", cwd=unrelated))
            assert listing["active_profile"] == "medical"
        portable_copy = unrelated / "copied-skill"
        shutil.copytree(project / "linkedin-agent", portable_copy, ignore=shutil.ignore_patterns("__pycache__"))
        copied_state = portable_copy / "scripts/state.py"
        listing = json.loads(run(copied_state, "profiles", cwd=unrelated))
        assert listing["active_profile"] == "medical"
        run(copied_state, "create-profile", "third", "--template", "general", cwd=unrelated)
        assert len(state("profiles")["profiles"]) == 3
        assert not (unrelated / "linkedin-agent-data").exists()
        run(setup, "--personal", "all")
        assert config.read_bytes() == before
        run(state_script, "--profile", "it", "report", "--save")
        assert list((data_dir / "profiles/it/reports").glob("*.md"))
        print("PASS: clean install, personal registration, portable memory pointer, profile onboarding, separate memory, approval, automation, journal, duplicate protection, reinstallation, Gemini bundles and reports.")


if __name__ == "__main__":
    main()
