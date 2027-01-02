# Sleipnr

This repository is public. Never put project names, client names, addresses, account numbers or keys in files, commits, branches, pull requests or issues. Real values go in `private/`, which git ignores.

## Boundary

Sleipnr is a general harness: it runs projects written in any language. It owns the server, the project accounts, the network, the agent and its sessions, waking and pausing. The project owns everything inside its account: languages, package managers, services, data, and the script that installs them.

- Nothing in this repository names a project's language or tool, or behaves differently because of one. What a project needs goes into the project's own repository.
- The server gets only the packages that `tests/test_boundary.py` lists. Before you add one there, ask whether Sleipnr would need it with no project on the server.
- A project's programs are started by its account's own services (`user@.service`), because these put them in the project's network and hide everyone else's programs. Start nothing for a project any other way: cron, `sudo -u p1` and plain SSH are outside. `server.py shell` goes in, and the tests in `internal/check` look from there with `inside`.
- A project has at most one GitHub account. If it has one, everything about its code goes through `lib/github.py` with that account, and never with the one that `gh` happens to use. Never show a token.
- What an agent may push, and in which pull requests it may write, is decided in `internal/gate/rules.go`, outside the project's account. Everything a project sends there can be a lie, also what Git reports about a branch, so compare it with the gatekeeper's own copy. When in doubt, refuse. The gatekeeper refuses a private file for a public repository, even after a yes. The tool `confirm_push` keeps its mark `requiresUserInteraction`: without it, the agent could answer for the person. Merging, closing and approving stay with a person, so there is no tool for them.
- A key for GitHub goes from the person to the gatekeeper and nowhere else: never into an argument, a message, a config file or a log. `lib/key_check.py` asks GitHub what it opens before `steps/ask_for_key.py` takes it. A limited key for one repository comes first, and the sign-in of `gh` only if GitHub offers no other.
- The gatekeeper reads what a project sends, so its unit, `internal/setup/files/project/gatekeeper@.service`, lists everything it can see. It may read all of that, whoever owns it: never add the disk, `/etc` or another project to the list.
- Code comes in through `lib/delivery.py`, without the files that Git ignores. Setup never installs or runs what came in.
- Only its owner decides which ignored files a project shares. `internal/mac/filesync` keeps them the same on both sides. Never read the shared files of a real project: test with made-up ones. Keys go only to the server, and so does data that programs on the Mac keep up to date. The Mac treats everything that comes back as untrusted.
- If a project can't do something from its own account, solve it for every project or not at all.

## AWS

The AWS account uses the new AWS experience. These rules are shortened from AWS's [starter rules](https://github.com/aws/agent-toolkit-for-aws/blob/main/rules/aws-starter-rules.md). The Agent Toolkit itself is deliberately not installed, because it would give every coding agent on the machine access to AWS.

- An AWS "project" contains one AWS account. People are "team members" invited by email, not IAM users. Do not create IAM users or assign roles to people.
- Billing, spend limits, team members and the selected Region are in [AWS Settings](https://settings.aws.com/). Budgets are in the Billing and Cost Management console.
- Create every regional resource in the selected Region, `eu-north-1`. Exceptions: CloudFront is global, and AWS WAF and CloudWatch Logs may use `us-east-1` when a global resource needs them.
- Do not use CloudFormation StackSets, Lambda@Edge, cross-Region replication, multi-Region KMS keys or Route 53 cross-Region routing.
- Not every AWS service is available. If one fails, run `aws freetier get-account-plan-state`, then check the [supported services](https://docs.aws.amazon.com/accounts/latest/reference/supported-services-sign-up-new.html) for that plan.
- If something that worked suddenly returns "Access Denied", ask whether a spend limit has paused the project or is about to. AWS blocks starting servers about 7 days before the limit would be reached.
- Use the limited `sleipnr-deploy` profile for server work, not the full sign-in. It and `sleipnr-build` come from `infra/aws/access.yaml`; do not widen either role without asking.
- Ask before creating anything that costs money, and after a failed attempt ask whether to keep or remove what was created.

## Servers

`./sleipnr` is the wizard for people: `setup`, `add`, `files`, `restore`, `status` and `remove`. Run `status` freely. The person runs the others themselves, because they ask for sign-ins and keys. To help someone with them, use the skill in `.agents/skills/sleipnr-setup/`. Change it together with the wizard: `tests/test_skill.py` compares the two.

`infra/server.py` creates, sets up and tests a server from a config in `private/`. Do not change a server by hand: change the code and run it again. Run `plan` and `check` freely, but ask before `apply`, `setup`, `start` and `stop`. Never make a test in `internal/check` weaker to get it to pass. Each one needs a way to fail in `check_test.go`.

`go run ./cmd/sleipnr files` syncs the shared files of a project. Ask before you run it. A project's file account (`p1-files`) works without the person's confirmation, so it must never be able to do anything but exchange the files on its list. Never weaken a test in `lib/door_test.py`, and never add to `tested_file_accounts` by hand.

AWS copies the disk every night if the person said yes. A copy holds every key on the server. Never read, share, put back or delete one yourself, and give no role more rights for them. An older disk brings older shared files: whatever puts one back stops the sync first and calls `start_over`, or they replace the newer ones on the Mac.

`go run ./cmd/sleipnr wake` sets up what wakes a server when Rex opens. Run its `plan` freely, but ask before every other command. Never print the secret, and never give the function more rights than starting that one server.

## Tailscale

Access rules live in `internal/mac/tailnet/rules.go` and device approval in `internal/mac/tailscale`, with real addresses in `private/NAME.tailnet.json`. Do not edit them in the admin console. Run `go run ./cmd/sleipnr tailnet show` and `plan` freely, but ask before `apply`. Never read, print or copy the key from the Keychain, and never loosen a rule or a test to make something work. The key and its token stay in the Go program: the wizard starts `tailnet serve` once per run and asks it through `lib/tailscale.py`, so that macOS asks the person only once. Never pass either of them to Python, a file or an argument.

## Code

In `infra/`, `wizard.py` and `server.py` are the commands, and neither imports the other. `steps/` holds the wizard's steps, and `lib/` what all commands share, one job per file. `aws/` holds what AWS gets, and `scripts/` what runs on the server. The scripts that `for_server.go` names become a part of the Go program, and setup installs them. Each file has its own test file, and what tests share is in `tests/fakes.py`.

Python scripts follow strict typing: no `Any`, Pydantic for files and API answers, frozen dataclasses inside.

Sleipnr is moving from Python to Go, one part at a time. The gatekeeper, the setup of a server, its tests, the file sync, the waking and the tailnet are there already. The wizard and `server.py` are still in Python. `cmd/sleipnr-server` is the program for a server, and the Mac sends it there for each setup and each check. `cmd/sleipnr` is the program for the Mac. The wizard runs it from `build/` through `lib/mac_program.py`, and so does macOS in the background. `lib/go_programs.py` builds both. `internal/gate` runs outside the project's account and decides, `internal/door` runs inside it and has no rights, and `internal/github` and `internal/protocol` serve them. `internal/setup` installs everything as root, except for what a project's own home gets: `home.go` runs as that project, because the files there can lead anywhere. The files that a server gets are in `internal/setup/files`, and those in `files/server` have the same path there. `internal/check` tests the server as root, and uses no code of the other parts. `tests/test_gatekeeper.py` starts the program as a server does, with real Git. `internal/exchange` reads and writes a project's shared files as that project, and `internal/sharing` has the rules for them, which the gatekeeper uses too. Everything that only the Mac needs is in `internal/mac`, which no part of a server may use. Its `filesync` talks to `internal/exchange` with the messages in `internal/wire`. Its `wake` is what wakes a server, its `tailnet` finds devices and has the access rules, its `tailscale` holds the key and changes what Tailscale allows, its `background` are the programs that macOS keeps running, and its `stacks` is for AWS. The function itself stays in Python, in `infra/aws`.

Some things exist in both languages, so change both:

- The check of a key, in `lib/key_check.py` and `internal/github/key_check.go`.
- What the config may say about names, regions and shared files: `lib/server_config.py`, `lib/shared_folder.py` and the names of folders in `lib/sources.py` have the same rules as `internal/mac/config` and `internal/sharing`. `tests/test_file_sync.py` compares them.
- What the config of a tailnet may say, in `lib/tailnet_config.py` and `internal/mac/config/tailnet.go`. `tests/test_tailnet_config.py` compares them.
- How a server and a project are found among the devices of the tailnet, in `lib/devices.py` and `internal/mac/tailnet`. This ends when `server.py` is in Go too.
- What the wizard says about waking, in `lib/wake_service.py` and `internal/mac/wake`. `tests/test_wake_service.py` compares them.
- How a stack in AWS is created and updated, in `lib/aws.py` and `internal/mac/stacks`. This ends when `server.py` is in Go too.

The Go code uses nothing but Go's own library, because it holds keys: ask before you add a package. `.golangci.yml` has the rules for it, also which part may use which. If a rule is wrong in one place, say why behind `//nolint:NAME //`.

After a change, run `./check`. It runs every check of both languages at the same time. GitHub runs the same for every push, but on Linux, without the few tests that ask macOS itself. On a Mac it runs only once a week. So run it on a Mac before you push: the wizard runs there. Once a week, GitHub also runs `./check fuzz`: random input for the Go tests that start with `Fuzz`. Write one for each new place where something arrives that an agent could have sent. `./check fix` formats the code first. New versions of the Go check tools come with `go get -tool -modfile=tools/NAME/go.mod PACKAGE@latest`.

Tests never reach Tailscale, AWS, GitHub or the Keychain. `tests/conftest.py` shuts out the sign-ins on this Mac, so never go around it.

## Coding agents

Rules and skills work with any coding agent. The rules are in this file, and `CLAUDE.md` only imports it. Skills are in `.agents/skills/`, and `.claude/skills/` links to them. Name no agent in them, unless the text is about the one that runs on the server.
