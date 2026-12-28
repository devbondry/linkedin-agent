# LinkedIn Agent 1.2.0

[Русский](README.md)

A personal, multi-profile Agent Skill for professional LinkedIn workflows in Codex, Claude Code, Gemini and Google Antigravity. This release is a tester preview.

## What it does

- Finds relevant professionals and drafts personalized invitations.
- Reviews public posts and prepares professional repost commentary in the owner's chosen languages.
- Keeps separate local profiles, preferences, drafts, action history and reports.
- Supports approval mode and a scoped automation mode. External actions require the owner's authorization, a verified account and a permitted browser or API connection.
- Supports the client's native Chrome tool, Microsoft Playwright MCP and optionally authorized LinkedIn APIs.

LinkedIn prohibits unauthorized software and AI automation of its website. Follow the platform's permissions and policies. Installation does not start outbound actions. [LinkedIn policy](https://www.linkedin.com/help/linkedin/answer/a1341387/prohibited-software-and-extensions).

## Install with one AI prompt

Paste this into Codex, Claude Code, Antigravity, or Gemini CLI in a local session:

> Install LinkedIn Agent for me from https://github.com/devbondry/linkedin-agent. Follow https://github.com/devbondry/linkedin-agent/blob/main/INSTALL.md and complete the installation yourself with your available local tools. Then set up my professional profile in approval mode and prepare one draft without sending anything.

The installing AI downloads the release, selects the Python interpreter, runs setup and registers the skill. Approve access prompts when required. For Gemini Desktop without a local shell, use the [Gemini starter bundle](https://github.com/devbondry/linkedin-agent/releases/download/v1.2.0/linkedin-agent-gemini-starter.zip), extract it, import the `linkedin-agent` folder through Skills → Create → Upload, and attach its sibling `linkedin-agent-data` folder to a task. No terminal is needed. If your AI can operate the import UI and local files, it can perform those steps for you.

See [INSTALL.md](INSTALL.md) for the installing AI's procedure.

## Manual installation

You need Python 3.11+ and your preferred AI client. For Playwright MCP, use Node.js 20+ and the official Playwright Extension. Installation was tested on macOS; Windows support is experimental (use `py -3` instead of `python3`, and install `tzdata` if needed).

Check `python3 --version`. If your system Python is older, install a supported version and use `python3.11` or `python3.12` in the commands below.

```bash
git clone https://github.com/devbondry/linkedin-agent.git
cd linkedin-agent
python3 linkedin-agent/scripts/setup.py
```

Alternatively, download the source archive from [Releases](https://github.com/devbondry/linkedin-agent/releases) and run the same setup command inside it. The installer provisions project-local skill discovery and a blank `personal` profile. A fresh installation can select a template with `--template it --profile-id it` or `--template medical --profile-id medical`.

Use `setup.py --personal all` to register the skill in the local user-level paths across supported clients. Choose `--personal shared` for Codex, Antigravity and Gemini CLI, or `--personal claude` for Claude Code. A local installation pointer keeps the same project and memory accessible from other workspaces.

Open the project in your AI client and prompt it:

> Use linkedin-agent. Set up my personal LinkedIn profile. Ask me for the required preferences, then prepare one sample invitation or repost draft without sending anything.

The agent will ask for your profile URL, professional role, topics, networking goals, languages and timezone. Verify the browser identity before permitting an external action. Approval is the initial mode.

| Client | How to start |
| --- | --- |
| Codex | Open the project and invoke `$linkedin-agent`. |
| Claude Code | Start Claude Code from the project directory and invoke `/linkedin-agent`. |
| Antigravity | Open the project and invoke `/linkedin-agent`. Restart the client if needed. |
| Gemini CLI | Open the project and select the skill in a version that supports Agent Skills. |
| Gemini Desktop | Download or generate `linkedin-agent-gemini.zip`, extract it, import the skill and attach your local `linkedin-agent-data` folder to a task. |

If skill discovery fails, point the client to `linkedin-agent/SKILL.md` and `linkedin-agent-data/`. Browser/MCP availability varies by client and session. Gemini Desktop requires an actually available local tool for live browser actions. [Codex](https://developers.openai.com/codex/skills), [Claude Code](https://code.claude.com/docs/en/skills), [Antigravity](https://antigravity.google/docs/skills/), [Gemini Apps](https://support.google.com/gemini/answer/18977944).

## Playwright MCP

Create a dedicated Chrome profile for LinkedIn, install the [official extension](https://chromewebstore.google.com/detail/playwright-extension/mmlmfjhmonkocbjadbfplnigmagldckm), and sign in. Locate the profile folder name (e.g. `Profile 1`) on `chrome://version` and run:

```bash
python3 linkedin-agent/scripts/setup.py --playwright --chrome-profile "Profile 1"
```

Restart your AI client and approve the connection in Chrome. The extension's permission technically covers signed-in sessions in the selected browser profile, so use a dedicated profile. The installer pins the tested package `@playwright/mcp@0.0.88`. [Official MCP](https://github.com/microsoft/playwright-mcp) · [Extension documentation](https://github.com/microsoft/playwright/blob/main/packages/extension/README.md).

## Invitation diagnostics

In the same chat where the invitations stopped, ask your AI:

> Run LinkedIn Agent invitation diagnostics. Check my connection and explain why the invitations were not sent. Give me a privacy-safe report.

The agent checks the current client's tools, local invitation queue, API configuration and available chat history. The report distinguishes confirmed results from unknown outcomes. Diagnostics run in read-only mode in both approval and automation. [Diagnostic commands](linkedin-agent/references/diagnostics.md)

## Local profiles and state

At the start of a new task, the skill checks [GitHub releases](https://github.com/devbondry/linkedin-agent/releases), including tester previews. You can accept the specific update or continue with your current version. Offline sessions continue normally. Say “Turn off update checks” or “Turn on update checks” to change the setting for this installation. For existing 1.0.x installs, ask your AI to upgrade using [INSTALL.md](INSTALL.md) once. In Gemini Desktop, import the [skill-only archive](https://github.com/devbondry/linkedin-agent/releases/download/v1.2.0/linkedin-agent-gemini.zip) and keep the existing memory folder. [Changelog](CHANGELOG.md) · [Update settings](linkedin-agent/references/updates.md)

```bash
python3 linkedin-agent/scripts/state.py profiles
python3 linkedin-agent/scripts/state.py create-profile work-it --template it --name "My IT profile"
python3 linkedin-agent/scripts/state.py use-profile work-it
python3 linkedin-agent/scripts/state.py --profile work-it set-mode approval
python3 linkedin-agent/scripts/state.py --profile work-it plan-actions
python3 linkedin-agent/scripts/state.py --profile work-it report --save
```

Switch modes through the agent or with `set-mode automation`. Mode selection alone does not run a task. Setup, action journaling and duplicate protection are local. The `linkedin-agent-data/` directory and generated client configuration are ignored by Git. Back up your local memory before updating; `git pull` and rerunning the setup script preserve it. For Gemini, re-import the updated skill archive.

## Tester checklist

Run the local smoke test in a temporary directory with synthetic records; it makes no LinkedIn calls.

```bash
python3 tests/smoke_test.py
```

Try setup, new-profile onboarding, drafting, approval gating, automation mode selection, profile isolation, and reports. Test native Chrome and Playwright first on a permitted test surface; perform live actions only within authorized scope. During development, real invitations and one repost were confirmed in ordinary Chrome. Playwright MCP worked on a synthetic test page; real extension access requires the tester's approval. End-to-end live action coverage across the four clients remains part of the preview testing program.

Report bugs via [Issues](https://github.com/devbondry/linkedin-agent/issues). Include your OS, client, connection type, and reproduction steps. Remove personal data and credentials from screenshots and logs.

Public tester preview. An open-source license has not yet been selected.
