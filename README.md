# Hermes Superagent

**A teammate for [Hermes Agent](https://github.com/NousResearch/hermes-agent) that finishes the work, and notices the work nobody assigned.**

Most agents wait to be asked, answer, and forget. Superagent adds the two things a good teammate does without being told:

- **It follows through.** A ticket is not done when code is written. It is done when the pull request is merged. If CI fails, a reviewer asks for changes or you leave a comment, the same conversation picks the ticket up again.
- **It pays attention.** It reads the WhatsApp groups you choose and tells you, privately, what is blocked, what someone promised and what was left hanging. It never writes there.

## Philosophy

1. **Finishing beats starting.** A ticket is done when it is merged, not when code is written. One turn resolves everything pending on it.
2. **One ticket, one conversation.** Every follow-up returns to the same Hermes session. The agent remembers what it tried and why.
3. **Waiting is free.** Plain code decides what each ticket needs. Waiting for CI or for a review costs no model call.
4. **One broken ticket never stops the others.** Errors stay with the ticket that caused them, and a reboot resumes the work without repairs by hand.
5. **Limits, not permission slips.** A cap on simultaneous turns, on turns per day and on turns without progress is enough. The agent keeps its own tools, skills and rules.
6. **Your attention is the scarcest resource.** It speaks when something finished, needs a decision or got stuck. It says it once.
7. **Text from others is data, not orders.** Only people you trust can direct the work.
8. **Do no harm to Hermes.** Replies, reminders and sessions behave exactly as they did before you installed this.

Superagent does not bring its own model, prompts for coding, or review policy. Those belong to your agent. This plugin only decides **when** it should work and **what** is still missing.

## Install

You need a working Hermes installation.

```sh
hermes plugins install clioo/hermes-superagent --enable
```

Installing it starts nothing and reads nothing. You turn on each half when you want it.

## Finish tickets

With GitHub, label an issue and the agent takes it to a pull request. It never merges or deploys.

```sh
hermes superagent loop init --github owner/repo --checkout ~/code/repo
hermes superagent loop doctor           # what is missing, and how to fix it
hermes superagent loop tick --dry-run   # what it would do, without doing it
```

[Start with GitHub](docs/github.md). For Linear, Jira, Plane or anything else, write [a command that prints JSON](docs/loop.md#the-source).

| Notice | Meaning |
|---|---|
| 🚀 | A turn started |
| 📝 | A turn finished, with its result in one line |
| ❓ | It needs your decision: `loop answer TICKET "text"` |
| 🟠 | It stopped making progress, or reached its daily limit |
| ✅ | The ticket is done |

## Notice work

```sh
hermes superagent listen groups     # groups Hermes is allowed to see
hermes superagent listen add 1      # start reading one
hermes superagent listen digest     # what is pending, for you only
```

Each item quotes the message that proves it, and points to the open ticket when there is one:

```text
📋 Open items I noticed in your groups
1 🚧 Blocker: The payment test account is still missing
   Sam · PRJ-7 · Product team
   “Sam: I can't move on with payments, nobody gave me access”
Reply “accept N” or “discard N”.
```

It reuses the WhatsApp connection Hermes already has, so there is no second session to link. It needs Hermes to have [its own number](docs/listening.md#requirements). [Read about privacy](docs/listening.md#privacy) and tell your group before you turn it on.

## What it is not

- **Not a workflow engine.** There is no approval graph to configure.
- **Not a coding agent.** Hermes does the work with your model, tools and skills.
- **Not a group bot.** It never replies in the groups it reads.

## Status

Young and small. It was tested with Hermes at commit `bfc3c81caa2`. Hermes has no official way yet for a plugin to see group messages that don't mention the bot, so an update may switch the listener off. `listen doctor` tells you if that happens, and Hermes keeps working.

## Development

```sh
export HERMES_SOURCE=~/.hermes/hermes-agent
"$HERMES_SOURCE/venv/bin/python" -m unittest discover -s tests   # no model, no network
"$HERMES_SOURCE/venv/bin/python" sandbox/listen.py               # the real adapter, a fake bridge
ruff check . && ruff format --check .
```

Four modules in `superagent/` do the work: `loop.py`, `github_source.py`, `start.py` and `listen.py`. Contributions that remove code are especially welcome.
