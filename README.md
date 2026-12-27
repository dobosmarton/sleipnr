# Sleipnr

Run coding agents for several projects without worrying that one project's agent can read another project's files.

Each client gets a server of its own, in the client's own cloud. Each project on it gets a Linux account and a network of its own, with its own agent login. You reach the projects from your Mac and your iPhone over a private network, and nothing is open to the internet.

**Status:** early trial. A wizard sets up one server at a time, from a Mac. So far it has set up one server from nothing, in about half an hour, and added a second project to it.

## How it fits together

```mermaid
flowchart LR
    subgraph tailnet [One client's private network]
        mac[Mac]
        phone[iPhone]
        subgraph server [One client's server]
            admin[ubuntu: setup and repairs]
            subgraph net1 [p1's own network]
                p1[p1: agent, files, login]
            end
            subgraph net2 [p2's own network]
                p2[p2: agent, files, login]
            end
        end
    end
    wake[Wake function in AWS]
    internet((Internet))
    mac -- setup, port 22 --> admin
    mac -- Rex, port 443 --> p1
    mac --> p2
    phone -- Rex, port 443 --> p1
    phone --> p2
    mac -. opening Rex .-> wake
    phone -.-> wake
    wake -. starts .-> server
    p1 --> internet
    p2 --> internet
```

Arrows show who starts a connection. A project can't start one to another project, the server, the Mac or the phone. Dotted arrows wake a sleeping server.

| Part | What it does |
|---|---|
| [AWS](infra/aws/server.yaml) | One ARM server per client, in a network of its own that accepts no incoming traffic |
| [Tailscale](infra/lib/tailnet_rules.py) | The private network. Its rules decide which device may reach what |
| [Rex](https://www.superlogical.com/rex/docs/linux/installation) | Shows the agent's sessions on the Mac and the phone. Each project runs its own |
| [Claude Code](https://code.claude.com/docs/en/setup) | The agent. Each project logs in with its own token |

Projects can be written in any language. Sleipnr brings the server, the accounts, the network and the agent, and each project installs its own languages and tools in its account. It has no admin rights there, so Ubuntu packages and Docker don't work yet.

The server switches itself off after 60 minutes without work, so you pay for the hours you use. Opening Rex on the phone or the Mac wakes it again.

## What is kept apart, and what isn't

- **Clients** never share a server, a network, a disk or a tailnet.
- **Projects of one client** share a server. Each has its own Linux account, private files and a network of its own. It can't see the programs or connections of another project, or open the sites that it runs on `localhost`.
- **The server** can't open connections to your Mac or phone, and holds no AWS credentials.

Known gaps between projects of the same client:

- Whoever gains full control of the server reaches every project on it.
- Every program in a project's account can read that project's agent token.

There are no backups yet, so push your work.

## Use it

```bash
./sleipnr setup
```

This walks you through everything, one step at a time, and does most of it itself. You can stop and continue whenever you like. `./sleipnr status` shows what is done, and `./sleipnr remove` deletes everything again.

**[The setup guide](infra/README.md)** says what you need and what it costs, and covers daily use and common problems.

**A coding agent can guide you.** Open this folder in it and ask for the `sleipnr-setup` skill: `/sleipnr-setup` in Claude Code, `$sleipnr-setup` in Codex. If your agent doesn't know skills, ask it to follow [this file](.agents/skills/sleipnr-setup/SKILL.md). It tells you what comes next and helps when a step stops. You still sign in and enter keys yourself.

## Work on the code

You need [uv](https://docs.astral.sh/uv/). It installs everything else.

```bash
uv sync
uv run ruff check . && uv run ruff format --check . && uv run mypy infra tests && uv run shellcheck sleipnr infra/scripts/*.sh .agents/skills/*/scripts/*.sh && uv run pytest
```

The tests run offline. They never reach AWS, Tailscale or a server.

This repository is public. Real names, addresses and account numbers belong in `private/`, which git ignores. The project rules are in [`AGENTS.md`](AGENTS.md).
