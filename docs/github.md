# Start with GitHub

Move issues forward without writing code. You need Hermes running, `gh auth login` done and write access to the repository.

```sh
hermes plugins install clioo/hermes-superagent --enable
gh repo clone owner/repo
hermes superagent loop init --github owner/repo --checkout "$PWD/repo"
gh label create superagent -R owner/repo
hermes superagent loop doctor
```

`init` creates `loop.private.yaml`, which only you can read and is never overwritten. It also creates a script in `~/.hermes/scripts/` and prints the command that schedules it. `doctor` tells you in one line how to fix each problem.

Add the `superagent` label to a small issue and rehearse. This spends no model calls and saves nothing:

```sh
hermes superagent loop tick --dry-run
```

To see it move now, run `hermes superagent loop tick`. To keep it going, use the `hermes cron create` command that `init` printed. The Hermes scheduler needs the gateway running (`hermes gateway status`). Replace `--deliver local` with your channel if you want the notices.

## What you will see

- Each labelled issue gets its own folder in `repo-superagent/`, next to your clone, and its own branch, `superagent/issue-N`. Your clone's files are not touched.
- The agent opens a pull request that closes the issue. Merging and deploying stay with you.
- If CI fails, there is a conflict, someone requests changes or a thread stays open, it returns to the same conversation.
- If it needs a decision, it asks in the issue and waits.
- It finishes when the pull request is merged or the issue is closed. Folders are not deleted for you: `git worktree remove PATH`.

## Who is in charge

Only comments from owners, members and collaborators of the repository can direct the work. Bots, and what the agent itself posts (it carries a hidden mark), do not open turns by commenting. In a public repository, label only issues you have read: the label is your authorization, and the text reaches an agent that acts with your permissions.
