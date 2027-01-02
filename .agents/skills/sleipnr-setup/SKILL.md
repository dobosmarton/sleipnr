---
name: sleipnr-setup
description: Set up, repair or remove a Sleipnr server together with a person, through the ./sleipnr wizard. Also to continue a setup that stopped, or to add a project.
allowed-tools: Bash(./sleipnr status *)
---

# Configure Sleipnr together with a person

The wizard, `./sleipnr setup`, does the work. The person is the **pilot**: they run it, sign in and answer its questions. You are the **co-pilot**: you see where the setup stands, say what comes next, and find out why something stopped.

- **The pilot runs `setup`, `add`, `files`, `restore` and `remove`** in the Terminal app, from the root of this repository. They ask questions and for keys, and a window that belongs to a coding agent or to Rex saves what it shows.
- **You run `./sleipnr status`.** It shows the same steps and changes nothing. macOS then asks the pilot for the Tailscale key, so tell them first: choose **Allow**, never **Always Allow**. Run it at the start, after a stop and at the end, not in between.
- **What else you may run** is in [`AGENTS.md`](../../../AGENTS.md), under Servers and Tailscale.
- **Secrets stay with the pilot.** That means the Tailscale key and access token, keys for GitHub, Claude tokens, sign-in links, and pictures of the question iOS asks about **Sleipnr Wake**. If one lands in this conversation, say so and have it replaced: see [Leaked](#leaked).

## Set up, or continue a setup

There is no saved progress. Each run looks at what is really there, skips what is done and continues, so the same command is right for a new server and for a half-finished one.

1. **Look.** Run `./sleipnr status`. "There is no … yet" means starting from zero. Otherwise read each line:

   | Sign | Meaning |
   |---|---|
   | ✓ | Done |
   | ○ | To do. "This comes after …" means that an earlier step comes first |
   | ? | It could not look. "Asleep" is normal, because the server pauses itself. Any other text is a problem to solve first |

   Done when you can say for every line that isn't ✓ why it isn't.

2. **Prepare.** Read [steps.md](steps.md) for those steps. Tell the pilot in one short list what they need at hand, what will cost money and what replaces something they have. Costs are in [`infra/README.md`](../../../infra/README.md), under Before you start. Done when the pilot says they have it all.

3. **Hand over.** Give the command, `./sleipnr setup NAME`. Say that Ctrl-C is safe at any point, and that you need the last lines if it stops. Then wait for the pilot.

4. **When it stops,** find the cause before you suggest anything: the message, then the step in [steps.md](steps.md), then When something goes wrong in [`infra/README.md`](../../../infra/README.md), then the code in `infra/steps/`. Fix that cause and have the pilot run the same command again. A failing test or a refused approval has found something: solve what it found, and leave the test, rule or role as it is.

5. **Finish.** Done when all three are true:
   - the wizard ended with "All tests passed" and "is ready"
   - `./sleipnr status` shows ✓ on every line
   - opening Rex wakes the server from sleep, once from the Mac and once from the iPhone

## Change something

- **Add a project, or more code:** the pilot runs `./sleipnr add NAME`.
- **Share other keys or data:** the pilot runs `./sleipnr files NAME`. Go through the list together first, as in [steps.md](steps.md), under Your answers.
- **Everything else:** edit `private/NAME.json`, then have the pilot run `./sleipnr setup NAME`. What each change needs is in [`infra/README.md`](../../../infra/README.md), under Change something. It says what restarts the server, and what would wipe its disk.

## Go back to an earlier day

`./sleipnr restore NAME` puts a copy of the disk back, from one of the last 7 nights, and then runs the setup. It takes back **all** projects on the server, with their commits, conversations and keys. If only a file or a commit is missing, look for it on the server first: Git keeps old commits, and Claude its conversations.

The pilot runs it, chooses the copy and types the name. It copies the disk first, so running it again can undo it. If it stops halfway, no shared files are synced until `./sleipnr setup` has run. Done when `./sleipnr status` shows ✓ on every line.

## Remove a server

`./sleipnr remove NAME` deletes the server, its disk and all work on it, for good.

1. **Hand over.** The pilot runs `./sleipnr remove NAME`. It offers to start the server, lists the work that exists only there, and asks whether the newest copy of the disk should stay. It deletes nothing before they type the name.

2. **Go through that work together** while it waits for the name. Files that Git ignores are not on the list, so ask about them. Done when the pilot has saved what they want to keep. If that takes longer, they stop with Ctrl-C and run it again later.

3. **Go through the list it ends with.** Only the pilot can do those parts. Before a new setup with the same name, only the devices matter, and they are listed only if the Tailscale key no longer works: an old device blocks the name. Otherwise, done when each item is confirmed.

4. **Check for leftovers that cost money.** `aws cloudformation list-stacks` must show every `sleipnr-`, `wake-` and `copies-` stack of this server as `DELETE_COMPLETE`. `aws ec2 describe-snapshots --owner-ids self` shows the copies that are left: only one that the pilot kept.

## Leaked

| What | Replace it like this |
|---|---|
| Tailscale access token | The pilot deletes it on the [Keys page](https://console.tailscale.com/admin/settings/keys) right away: it can do everything they can |
| Tailscale key | The pilot deletes it under [Trust credentials](https://console.tailscale.com/admin/settings/trust-credentials) and runs `setup` again |
| Key for GitHub | The pilot deletes it on [GitHub's page](https://github.com/settings/personal-access-tokens) right away and runs `setup`, which asks for a new one |
| Claude token | The pilot runs `uv run infra/server.py shell private/NAME.json p1` in the Terminal app, and there `sleipnr-claude-login`, for a new one. The old one works until it is revoked or a year is over. Anthropic documents no way to revoke it: look under Settings > Claude Code in claude.ai, and if it isn't there, ask Anthropic's support |
| Wake secret | `go run ./cmd/sleipnr wake renew private/NAME.json`, after a yes. Then tap **Sleipnr Wake** on the iPhone |
| Sign-in link | Stop the wizard with Ctrl-C and run it again. Then look for unknown devices on the [Machines page](https://login.tailscale.com/admin/machines) |
