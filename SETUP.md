# Set up Harper Projects

[Overview](README.md) · [Daily use](GUIDE.md) · [Interactive walkthrough](https://saman-mb.github.io/harper-projects/)

This guide is for a new installation on a Mac. Follow the steps as your normal user. The installer refuses to overwrite an existing installation. It leaves all Hermes logins, chat history, profiles, models and scheduled jobs alone.

## Before you install

- Use a logged-in Mac with `launchctl` and `/usr/bin/sandbox-exec`. The worker needs the Mac awake during a job. Linux and Windows workers are unsupported.
- Install [Git](https://git-scm.com/downloads/mac) and [uv](https://docs.astral.sh/uv/getting-started/installation/). These commands use uv's managed CPython 3.14 because Python builds with other filesystem layouts may fail the sandbox check.
- Set up [Hermes Agent](https://github.com/NousResearch/hermes-agent) in the default home with the source at `~/.hermes/hermes-agent`. Confirm your private chat and gateway work first. The integration was developed against Hermes Agent 0.23.0 and depends on its plugin hooks, session format and Bot Chat delivery module. Other builds may differ.
- Configure [Cuttle](https://github.com/saman-mb/cuttle) with a working local router, the standard `~/.cuttle/master.key` file and a loaded, idle chat model. Use a named placement you trust. For on-device processing, select a backend on this Mac. A local router may also serve other hosts. The model should support plain-text chat completions and report token usage.

## Get the code

```sh
git clone https://github.com/saman-mb/harper-projects.git
cd harper-projects
uv python install 3.14
uv run --no-project --managed-python --python 3.14 python -IB -m unittest discover -s tests
```

## Choose your model

```sh
uv run --no-project --managed-python --python 3.14 python -IB install.py --list
```

Each line gives the alias, host, backend and model ID. Replace the two example values below with the first two columns of one line. Choose a unique placement. The `auto` alias is excluded. Use the same terminal for the next steps.

```sh
model_alias='example-alias'
model_host='example-host'
uv run --no-project --managed-python --python 3.14 python -IB install.py --check --alias "$model_alias" --host "$model_host"
```

The check reads Cuttle health, imports Hermes delivery helpers and runs a tiny test in the macOS sandbox. It does not send a prompt or install files. If Hermes uses a different Python, add `--hermes-python /absolute/path/to/its/python` to both the check and the install commands.

## Install and start

Read the source before enabling a plugin. Stop if the checks failed. Restarting Hermes briefly interrupts chat, so finish other active conversations first.

```sh
uv run --no-project --managed-python --python 3.14 python -IB install.py --alias "$model_alias" --host "$model_host"
hermes plugins enable harper-projects
hermes gateway restart --detach
launchctl bootstrap "gui/$(id -u)" "$HOME/Library/LaunchAgents/local.harper.projects.plist"
```

The installer uses an explicit list of program files. It writes the worker and route under `~/.local/share/harper-projects`, the command plugin under `~/.hermes/plugins/harper-projects`, a pairing helper under `~/.local/bin` and a user LaunchAgent. It links to the selected Python interpreters. Keep them installed. The agent starts at login. Hermes and Cuttle have separate startup settings.

### Optional named chats

The worker uses the bundled Remy and Eden role instructions without requiring extra accounts or profiles. To see them as separate chats too, check `hermes profile list` and create only missing profiles with `hermes profile create remy` and `hermes profile create eden`. Configure their chat models in Hermes. Review [Harper](roles/harper.md), [Remy](roles/remy.md) and [Eden](roles/eden.md) and merge the instructions you want into the appropriate profile's `SOUL.md`. The default profile hosts the project commands. The installer never replaces your chat personas. Use the current team names when merging role instructions. The worker and project help use simple first names from the default, `remy` and `eden` profiles’ display titles (for example, `Robin · Coordinator`). Keep the underlying profile IDs unchanged. The command prefix stays `/harper`.

## Verify the installation

```sh
launchctl print "gui/$(id -u)/local.harper.projects" | grep 'state ='
hermes gateway status
```

Send `/harper brief` in your private default Hermes session. Expect an empty inbox or a request to pair a phone. Unknown command means you should check `hermes plugins list` and restart the gateway after enabling the plugin.

For a real model check, run this optional test from your clone. It uses the installed route, local compute and a disposable project folder. It expects a specific small arithmetic fix. It never submits a project to the live queue.

```sh
uv run --no-project --managed-python --python 3.14 python -IB tests/smoke.py
```

## Pair the phone

1. Use your existing private connection to the Hermes gateway. If you use a VPN, keep it connected. Enter your own gateway URL and the Hermes sign-in method you already use. The GitHub Pages site cannot sign you in.
2. Open the pinned default Bot Chat. Run `~/.local/bin/harper-pair` in a private interactive Mac terminal or SSH session.
3. Paste the one-time `/harper link …` command into that chat within five minutes. Treat it like a password. The next link replaces the previous pairing.
4. Ask “Which projects have Auto Mode enabled?” and follow the [conversation example](GUIDE.md#start-in-plain-language). The phone link is separate from the gateway login.

The verified private owner Bot Chat can ask about Auto Mode activity before pairing. It gets counts only. Project names, briefs and controls require a linked mobile chat. Other unlinked mobile sessions receive pairing instructions.

To unlink, run `~/.local/bin/harper-pair revoke` in the terminal. Cancel any work you want stopped before revoking. If Hermes replaces the pinned session, link the new one. Use `/harper alerts off` to silence project notices. Chat delivery is best effort. Check the brief for decisions even if the phone shows no notification.

## Natural conversations

Link the default private Bot Chat once. It handles ordinary project requests and decisions without command syntax. This depends on Hermes providing native submission metadata. Unsupported or unlinked clients retain manual controls. To check that your conversation is recognized, ask to start a small project. A review card should appear before work can start. Never treat free-form model output as confirmation.

When the owner supplies a link during intake, the plugin can read a public HTTPS page or the README at a GitHub repository root. It first looks for a matching local GitHub origin under `~/dev`. It uses no login cookies or account credentials to fetch links. Give a direct link without query parameters. Private pages, JavaScript-only apps, private network hosts, IPv6-only servers and cross-site redirects may need a description instead. For private GitHub projects, a same-named local checkout with a matching origin and README works.

Intake stores a short snapshot of the source on the Mac. The local model uses that snapshot for questions and, after approval, the team works from the same excerpt. It does not clone, install, execute downloaded instructions or watch the URL for changes. Start a fresh proposal to refresh the snapshot. Only submit material you are comfortable sharing with your configured local model.

A short-lived proposal can use the names of eligible files in an explicitly mentioned local repository. When assembling a proposal the local controller validates the selected files and fingerprints their contents. It sends the model the brief, relevant project context and file inventory. The worker receives the selected source contents only after approval. Drafts, approval receipts and project records are stored locally. Removing a phone link prevents further approvals from that chat.

## Background operation

The existing project worker watches the queue across chat sessions. New chat approvals cover the full goal within the limits on the proposal. No extra cron job is needed. Keep the Mac awake while work runs. See [background operation and limits](GUIDE.md#what-continues-while-youre-away). Manual approvals remain single runs.

## Privacy and trust

This is for one trusted operator on their own Mac. Keep Hermes private and authenticated. Do not expose it through the public site. A process or agent with unrestricted access to your account can change the local files and records. Restrict unrelated agent tools accordingly.

The worker sends the task context, approved reference excerpt and selected files to the configured Cuttle route. Ordinary Hermes chat, command histories, optional notices and remote model hosts can have separate retention and billing policies. Choose your own trusted local settings. The secret filter can miss sensitive data. Never include passwords or sensitive files. The private database, patches and snapshots are stored unencrypted under your account. Protect your Mac and backups.

Use trusted source and test files. The macOS sandbox restricts test access to the copy, runtime and system resources and denies network, child creation and file writes. It is a defense in depth measure. Generated code and a passing model review still require owner inspection.

## Troubleshooting and removal

| Symptom | Next step |
| --- | --- |
| Local route held | Check `cuttle status --json` privately. Confirm the alias, host, backend and exact model ID are still loaded, healthy and idle. Review again after resolving the cause. |
| Missing plugin or pairing refused | Use the default private profile. Check plugin status and the pinned Bot Chat. Pair again if the session changed. |
| Sandbox fails | Use the managed Python command above. Include locally imported source files in scope and a standard-library unittest file. |
| Worker unavailable | Check `~/.local/share/harper-projects/runner.log`, the login session and `launchctl print`. A restarted worker holds interrupted work for review. |
| Existing installation | The installer stops before overwriting anything. Back up the existing files and review any differences before changing versions. |

To disable the worker, cancel active work first. Then run the following. The commands retain your data.

```sh
launchctl bootout "gui/$(id -u)/local.harper.projects"
hermes plugins disable harper-projects
hermes gateway restart --detach
```

Move the LaunchAgent plist out of `~/Library/LaunchAgents` to prevent it loading on the next login. For complete removal, archive the plugin directory, helper, plist and runtime directory listed above outside their discovery paths. Preserve the entire private directory, including its database, if you want your project history. The clone is independent of the installed copy.
