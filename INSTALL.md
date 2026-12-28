# AI-assisted installation

These instructions are for an AI client that has been asked by its user to install LinkedIn Agent. Complete the installation yourself with the tools available in the user's local environment. A command shown here is for the installing AI to execute, not for the user to type. Stop for authentication or access approvals required by the client or operating system.

## User prompt

> Install LinkedIn Agent for me from https://github.com/devbondry/linkedin-agent. Follow https://github.com/devbondry/linkedin-agent/blob/main/INSTALL.md and complete the installation yourself. Use your available local tools. Only ask me for information or permission if needed. When you're done, set up my professional profile in approval mode and prepare one draft without sending anything.

## 1. Identify the environment

- Use a local session with file and process access for Codex, Claude Code, Antigravity or Gemini CLI. Detect the OS, writable folders, installed Python interpreters and the client you are running in.
- If there is a known existing local installation, inspect its repository and profile data paths before updating. Keep its configuration and history.
- If the current client is Gemini Apps or Gemini Desktop without a local shell, follow the Gemini starter instructions below. If the client has a permitted local tool that can install/import the skill, use it yourself.

## 2. Download or update the project

Use a dedicated local folder, for example `~/LinkedIn-Agent` (or an absolute path inside a writable local workspace). Never replace an unrelated existing folder. Prefer the latest tested release, currently `v1.2.0`, from the official repository. If the GitHub release version changes, use the actual published tag rather than inventing a version.

Example for a fresh installation with Git:

```bash
git clone --branch v1.2.0 https://github.com/devbondry/linkedin-agent.git ~/LinkedIn-Agent
```

If Git is unavailable, download the source archive from https://github.com/devbondry/linkedin-agent/releases/tag/v1.2.0 and extract it to the chosen folder. If the same project already exists, preserve local data and tracked edits; fetch the released updates and update only when safe. Confirm the downloaded source is from `devbondry/linkedin-agent` and inspect `linkedin-agent/scripts/setup.py` before running it.

## 3. Run setup with the client's tools

For an existing installation, upgrade in place. If `scripts/updates.py` is present, use its `check` command and install the explicitly approved version with `install X.Y.Z`. For 1.0.x, which predates automatic checks, use the official repository and the exact published tag. Preserve the existing `linkedin-agent-data` directory, `local-installation.json`, project configuration and skill links. In a clean Git checkout, fetch the tag and fast-forward only. In an extracted source archive, use the new release's source archive in a separate staging directory. Verify its `VERSION`, preserve any local edits and replace only the packaged Skill files, including `scripts/setup.py`, along with the root `VERSION`. Run the updated `setup.py --refresh` to refresh installed copies and archives. Verify `setup.py --check` and `state.py profiles` before resuming. If the user already has a profile, resume with that profile and mode. For an imported Gemini Desktop skill, use the skill-only ZIP in step 5.

Verify Python 3.11 or newer. Detect the correct executable (`python3.11`, `python3.12`, `python3`, or `py -3` on Windows). If Python is missing, use a supported installation method from an official source when authorized; handle any OS permissions. On Windows, install `tzdata` using the selected Python only if timezone data is unavailable. The default installation needs no Node.js.

From the downloaded project directory, run the setup script using the verified interpreter. For a personal installation, register the current AI client so a user can reuse the skill from other projects:

| Current client | Argument to setup.py |
| --- | --- |
| Codex | `--personal shared` |
| Claude Code | `--personal claude` |
| Antigravity | `--personal shared` |
| Gemini CLI | `--personal shared` |
| All local clients, if the user requests it | `--personal all` |
| Workspace-only installation | No `--personal` argument |

For example, the installing AI runs:

```bash
python3 linkedin-agent/scripts/setup.py --personal shared
python3 linkedin-agent/scripts/setup.py --check
python3 linkedin-agent/scripts/state.py profiles
```

Use your actual Python executable and folder. If the environment only permits workspace-scoped writes, install in that workspace and use the explicit path to `linkedin-agent/SKILL.md`. Personal registration creates a local `local-installation.json` next to the skill with the absolute project, memory and Python paths; the installing and subsequent AI can use it from any workspace. Gemini Apps archives never include that file or the owner's data.

Verify the selected client's registration, the initialized local `linkedin-agent-data/profiles.json` and the installed skill location. If necessary, reload skills or start a fresh conversation in the local client. During the current conversation, read and apply the installed `linkedin-agent/SKILL.md` directly so onboarding can begin immediately. Tell the owner where the installation and data live.

## 4. Browser setup when requested

If native Chrome control already works, it is ready for permitted browser tasks. If the owner requests Playwright MCP, check for Node.js 20+ and the official Playwright Extension. For a dedicated Chrome profile, ask the owner to select or log into that profile if necessary. Verify the actual profile directory (for example `Profile 1` from `chrome://version`). Use the setup command with the actual directory:

```bash
python3 linkedin-agent/scripts/setup.py --personal shared --playwright --chrome-profile "Profile 1"
```

Use the same personal argument chosen in step 3, or omit it for a workspace-only install. This registers the official pinned package in the project's client configuration. Open or continue in that project so its MCP configuration is available. If project MCP configuration is unavailable, use your client's documented per-user registration mechanism only with the user's authorization. The extension requires the owner to approve connecting to the browser profile. This may expose all authenticated sessions in that profile, so use a separate LinkedIn profile. Never bypass browser permissions or sign-in. Installation alone does not send anything.

## 5. Gemini Desktop / Gemini Apps without local shell access

Use the [Gemini starter bundle](https://github.com/devbondry/linkedin-agent/releases/download/v1.2.0/linkedin-agent-gemini-starter.zip). It contains a Skill folder and a brand-new local memory folder. No owner information is bundled.

If you can operate the local files and skill import UI under the user's permissions, download, extract and import the `linkedin-agent` folder. Attach the sibling `linkedin-agent-data` folder to a local task. If the active Gemini session cannot perform these actions, give the user the direct bundle link and ask them to import the skill folder using Skills → Create → Upload, and attach the sibling data folder to the task. This path requires no terminal or Python. Gemini availability, including ability to run scripts or operate a real browser, depends on the client and task mode.

If the user already has a profile memory, import only the [skill update ZIP](https://github.com/devbondry/linkedin-agent/releases/download/v1.2.0/linkedin-agent-gemini.zip) and keep their current data folder.

Once the skill and data are available, begin onboarding. Confirm the owner's actual profile before permitted external actions and keep first-run mode `approval`. If file writing or browser execution is unavailable, prepare draft text and explain the actual limitations. [Official Gemini import guide](https://support.google.com/gemini/answer/18977944).

## 6. Finish onboarding

Ask for professional identity, LinkedIn profile URL, topics, networking goals, languages and timezone. Configure the local profile, collect one practice draft and report what was installed. Do not start contacting people or posting as part of installation.

The tested Skill paths are documented by [Codex](https://developers.openai.com/codex/skills), [Claude Code](https://code.claude.com/docs/en/skills), [Antigravity](https://antigravity.google/docs/skills/) and [Gemini CLI](https://geminicli.com/docs/cli/skills/). Use only capabilities actually available in your current client.
