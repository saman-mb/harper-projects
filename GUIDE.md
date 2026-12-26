# Working with Harper

[Setup](SETUP.md) · [Walkthrough](https://saman-mb.github.io/harper-projects/)

Use the default private conversation in Hermes. Send one command per message. You can talk through the work first and ask Harper to suggest a goal or a testable definition of done. Only the project commands change the queue.

## Start in plain language

Ask “How does Auto Mode work?” or send `/harper automode` for a short explanation of the local workflow. Describe the result you want and ask the coordinator to help define success. You can submit the agreed brief for a new project in one message.

```text
/harper draft fieldnotes :: Describe offline search :: none :: Two sentences with a train example :: No performance claims
```

The five fields are name, goal, files, definition of done and limits. Use `::` only between fields. For code use a files field such as `calc.py | - | test_calc.py`. The proposal still needs the owner's separate approval. A conversation alone cannot start work.

The guided example below is an alternative way to create the same project. Choose one method per new name.

## Your first brief

```text
/harper new fieldnotes
/harper goal Draft a release note. The only change is offline search.
/harper files none
/harper done Two sentences. Say what changed and why it helps on a train.
/harper limits No performance claims. No publishing.
```

Harper presents the agreement. Review it, or send a field again to change it. Use the exact `/harper go …` command on the new card. Each code applies to one version. A proposal expires after 30 minutes. Use `/harper revise` to review again.

After approval the coordinator plans the work. A separate permission check can hold the plan. Remy drafts, checks run and Eden reviews. A failed check can trigger one repair. Review any blocker with `/harper evidence`. Clarify the goal or scope before granting more work.

## Try a patch

Use the name of an existing folder directly under `~/dev`. Project names begin with a lowercase letter and may contain lowercase letters, numbers and hyphens. For this example, assume `~/dev/calculator` contains `calc.py` and `test_calc.py`.

```text
/harper new calculator
/harper goal Fix add(a, b) so it returns the sum.
/harper files calc.py | - | test_calc.py
/harper done Pass the existing tests for positive and negative numbers. Preserve the function signature.
/harper limits Only change the arithmetic operator. Leave the tests untouched.
```

The files field takes **editable targets | read-only inputs | test**. Put a dash in unused groups. Separate multiple paths with commas. A read-only example is `/harper files - | README.md,calc.py | -`. For an answer based on the brief alone, use `/harper files none`.

Choose at most four editable files, twelve files overall, 48,000 bytes per input and 80,000 bytes total. Paths must be relative. Avoid hidden files, links, secrets and binary files. Edits require one existing `test_*.py` file containing standard-library unittest cases. Include all local imports. Checks run on a copy with no dependency installation. The worker does not run a project's full build.

## Review and decide

| Command | What it does |
| --- | --- |
| `/harper activity` | Show how many projects are running, queued or paused. You can also ask “Which projects have Auto Mode enabled?” |
| `/harper brief` or `/harper projects` | Show decisions first across all tracked projects. |
| `/harper use calculator` | Switch the current conversation to a project. |
| `/harper show` | Show the current agreement and available approval. |
| `/harper plan` | Read the coordinator's plan. |
| `/harper evidence` | See the recent checks and review for this revision. |
| `/harper result`, `/harper diff` | Inspect the output. Append a page number for longer results. |
| `/harper path` | Find the artifact directory on the Mac. |
| `/harper pause`, `/harper resume`, `/harper cancel` | Control the selected job. An in-flight call can finish. A pause keeps the original deadline and budget. |
| `/harper history`, `/harper version 1` | Check recent activity or preview an earlier verified result. |
| `/harper memory` | Read the saved notes and summaries of accepted goals. |
| `/harper next GOAL` | Start the next milestone and specify its own files, checks and limits. |
| `/harper note TEXT` | Save a decision while drafting. Changing a proposal requires a fresh approval. |
| `/harper archive calculator` | Hide the project and retain its records. Cancel active work first. |
| `/harper alerts on` or `/harper alerts off` | Set decision notifications for the paired chat. |

Review the evidence against your original criteria before using the exact `/harper accept …` command from the current card. Acceptance records your decision. The original files remain untouched. For code, inspect `changes.patch` at the path reported by Harper and run your normal repository checks before applying it yourself.

Two projects can progress concurrently. The model handles one turn at a time. Each approval covers at most 30 minutes and 12 model calls. Include any facts from previous work that the next milestone needs. A saved goal summary does not contain the full previous result.
