# Harper Projects

[Try the walkthrough](https://saman-mb.github.io/harper-projects/) · [Set up on macOS](SETUP.md) · [Commands and examples](GUIDE.md)

Give a local agent a project brief, define what counts as done and review the result from a private Hermes conversation. Harper Projects runs on your Mac with [Hermes Agent](https://github.com/NousResearch/hermes-agent) and [Cuttle](https://github.com/saman-mb/cuttle).

A project can produce a written answer or a tested patch. In private chat, approve the goal once. The team chooses the next milestone, checks each increment and continues until it finishes or needs your help. Nothing gets merged, published or sent to a third party by the project worker.

## Just talk to your coordinator

In a [linked private Hermes conversation](SETUP.md#pair-the-phone), try this.

You can say “Auto on a new project” and follow up with a GitHub repository, website or rough idea. The coordinator checks the supplied source and asks about missing decisions. You can also give the full brief up front.

> Start a project called Fieldnotes. Write two sentences about offline search for commuters. Keep it factual and don’t publish anything.

The coordinator proposes a goal, success criteria and limits. Reply “Make it one sentence” to revise, or “Yes, go ahead” directly under the proposal. Ask “How’s it going?” or “Show me the result” when you want an update. The [guide](GUIDE.md) also covers the optional manual controls.

## Who does what

| Role | Responsibility |
| --- | --- |
| Harper | Collects the agreement, preserves project history and presents decisions in Hermes. |
| Remy | Drafts the report or candidate changes in a private workspace. |
| Eden | Reviews the original agreement, candidate and check results in a fresh context. |
| Owner | Sets the scope, approves work, inspects the evidence and decides what to apply. |

The roles use separate prompts on the same local model. A separate permission pass can hold a plan. Code enforces the work limits, file selection and approval checks. Model review can still miss mistakes.

## What runs locally

- One SQLite queue, two active project slots, one model request at a time.
- Approve a proposal within 30 minutes. Auto Mode then works until the goal is verified, you stop it or a blocker needs your decision. There is no project deadline or milestone cap. Each milestone allows 12 local model calls and one repair. Manual single runs retain their 30-minute limit.
- Per-project notes, accepted goal summaries, versioned local artifacts and an activity log.
- A pinned Cuttle placement. The worker stops if it cannot confirm the route. It has no cloud fallback.
- A macOS LaunchAgent, a Hermes command plugin and optional decision notices in the paired Bot Chat.

## Current limits

The worker monitors its own project queue. Monitoring another live system or redeploying software requires a separate integration.

This is a single-owner macOS project. Code tasks require an existing Python `unittest` module that works in a restricted copy. Reports can use an explicit selection of text files. The worker never applies patches. The site is a browser-only example with no access to a running installation.

Your Hermes chat model, tools, network access and mobile client are separate services. Read the [trust boundaries](SETUP.md#privacy-and-trust) before using private material. A successful automated review is one piece of evidence.

## Development

With [uv](https://docs.astral.sh/uv/) installed on macOS, run the isolated test suite without a model or Hermes account.

```sh
uv run --no-project --managed-python --python 3.14 python -IB -m unittest discover -s tests
```

The optional [local smoke test](SETUP.md#verify-the-installation) runs a real model against a temporary broken calculator.

Independent project, inspired by agent coordination in Claude Code. No affiliation with Anthropic or Nous Research. Distributed under [Apache-2.0](LICENSE). See [NOTICE](NOTICE) for Cuttle attribution.
