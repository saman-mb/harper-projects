# Working with Harper

[Setup](SETUP.md) · [Walkthrough](https://saman-mb.github.io/harper-projects/)

## Start in plain language

Use the [linked private default Bot Chat](SETUP.md#pair-the-phone). An ordinary message is enough.

Say “Auto on a new project.” You can send the source next or include it in your first message.

- Share a GitHub repository root or a public HTTPS webpage. The coordinator reads a short excerpt, then asks which outcome to pursue if your intent is unclear.
- Or describe your idea and what success would look like. For example, “Help more readers save their first article. We measure that during the first visit.”
- If you need code changes, share the matching project on the Mac and a test that can check the work. A link gives the team context only. If the team needs other access or a new integration, settle that before approving the goal.

A specific request can go straight to a proposal.

> I want you to manage a new project called Fieldnotes. Draft a release note for offline search. Two sentences, for commuters. No performance claims or publishing.

The coordinator asks about missing decisions or returns a review card. Reply with a correction or say “Yes, go ahead” directly below the card. That reply authorizes the whole proposed goal within the displayed limits. A different conversation, expired card or changed inputs require fresh review. You can say “Show me the proposal” to return to a current card.

Ask “How’s it going?”, “Pause Fieldnotes”, “Resume it”, “Cancel Fieldnotes”, “Show me the evidence” or “Show me the result”. To record acceptance, reply directly to the displayed result. Nothing gets applied to your working tree. If the chat contains multiple possible targets, name the project in the request.

This workflow requires a direct interactive message in the linked local Bot Chat. General questions, notifications, remote messaging platforms and agent-generated content do not authorize work. Model-assisted intake uses the configured local route. It keeps a short conversation for the draft and can inspect eligible source filenames in named local project folders. No model has an approval tool.

## What continues while you’re away

Once you approve the goal, the Mac checks the local queue every few seconds. Keep it awake with the local model and worker available. You can close the chat. No model runs just to poll an idle queue.

Harper chooses the next useful milestone. If you requested separate reviews, the proposal lists those steps and the queue enforces their order. Remy produces a cumulative draft or candidate patch. Eden checks the new work against your original criteria, including previous work. A verified increment with specific remaining work goes back into the queue with the reviewed draft and feedback. The team can repair an unsuccessful attempt once. Only a review of the full goal can finish the job. A result or a hold goes to your decision inbox. Phone delivery depends on the paired chat being available.

You have 30 minutes to approve a proposal. Once approved, Auto Mode has no project deadline or milestone limit. Pausing preserves your progress and the remaining allowance for that step. Each milestone allows 12 local model calls and one repair. When the model is busy, the worker retries after one minute, then five, then every 15 minutes. A request refused before inference uses no model allowance. Restart recovery has three retries per step. Repeated outputs, changed inputs or routing, missing permission, failed checks or an exhausted step allowance stop progress for review. Ask what happened or request the evidence.

The team stops at the agreed outcome. It never invents follow-on projects or applies a patch. A fresh goal needs a new agreement. Manual approvals and existing jobs retain their original limits.

## Optional manual controls

The following commands remain available for users who prefer step-by-step entry.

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
| `/harper pause`, `/harper resume`, `/harper cancel` | Control the selected job. An in-flight call can finish. Pausing preserves the remaining budget. A timed manual run keeps its original deadline. |
| `/harper history`, `/harper version 1` | Check recent activity or preview an earlier verified result. |
| `/harper memory` | Read the saved notes and summaries of accepted goals. |
| `/harper next GOAL` | Start the next milestone and specify its own files, checks and limits. |
| `/harper note TEXT` | Save a decision while drafting. Changing a proposal requires a fresh approval. |
| `/harper archive calculator` | Hide the project and retain its records. Cancel active work first. |
| `/harper alerts on` or `/harper alerts off` | Set decision notifications for the paired chat. |

Review the evidence against your original criteria before using the exact `/harper accept …` command from the current card. Acceptance records your decision. The original files remain untouched. For code, inspect `changes.patch` at the path reported by Harper and run your normal repository checks before applying it yourself.

Two projects can progress concurrently. The model handles one turn at a time. Each manual single-run approval covers at most 30 minutes and 12 model calls. Include any facts from previous work that the next milestone needs. A saved goal summary does not contain the full previous result.
