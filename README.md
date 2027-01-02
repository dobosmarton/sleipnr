# Sleipnr

Run coding agents for several projects without worrying that one project's agent can read another project's files.

Each client gets a server of its own, in the client's own cloud. Each project on it gets a Linux account and a network of its own, with its own agent login. You reach the projects from your Mac and your iPhone over a private network, and nothing is open to the internet.

**Status:** early trial. A wizard sets up one server at a time, from a Mac. So far it has set up one server from nothing, in about half an hour, and added a second project to it. The figure below shows the goal: a second client hasn't been tried yet.

## How it fits together

```mermaid
flowchart LR
    subgraph you [Your devices]
        mac[Mac]
        phone[iPhone]
    end
    subgraph clientA [Client A: own AWS account and private network]
        wakeA[Wake function]
        subgraph serverA [Client A's server]
            a1["Project p1<br/>own agent, files,<br/>login and network"]
            a2["Project p2<br/>own agent, files,<br/>login and network"]
        end
    end
    subgraph clientB [Client B: own AWS account and private network]
        wakeB[Wake function]
        subgraph serverB [Client B's server]
            b1["Project p1<br/>own agent, files,<br/>login and network"]
            b2["Project p2<br/>own agent, files,<br/>login and network"]
        end
    end
    you -- Rex, while connected to A --> serverA
    you -- Rex, while connected to B --> serverB
    you -. opening Rex .-> wakeA
    you -. opening Rex .-> wakeB
    wakeA -. starts .-> serverA
    wakeB -. starts .-> serverB
```

- **One client at a time.** The Mac and the iPhone are connected to one client's network. To work for another client, switch the account in Tailscale.
- **Arrows show who starts a connection.** None leads from one client to another. A project can reach the internet, but not another project, its server, the Mac or the phone.
- **Dotted arrows wake sleeping servers.** Opening Rex wakes the servers of all clients. One that nobody uses pauses again after 15 minutes.

| Part | What it does |
|---|---|
| [AWS](infra/aws/server.yaml) | One ARM server per client, in a network of its own that accepts no incoming traffic |
| [Tailscale](internal/mac/tailnet/rules.go) | The private network. Its rules decide which device may reach what |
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
- Every program in a project's account can read that project's agent token, and the keys you share with it.

AWS can copy the server's disk every night, and keeps the last 7 copies. The wizard asks whether you want that. Still, push your work.

## Use it

```bash
./sleipnr setup
```

This walks you through everything, one step at a time, and does most of it itself. You can stop and continue whenever you like.

**It brings your code along.** For each project, drag its folder into the window or paste its Git address. Your Mac fetches and sends it, so the server needs no key for that, not even for a private repository.

**Agents work on GitHub without seeing a key.** A gatekeeper on the server holds one for each repository. Through it, an agent pushes its own branches and opens pull requests. Merging stays with you.

**It shares the keys and data that Git ignores.** You choose which. From then on they are the same on your Mac and on the server: save your `.env` here, and it is there a few seconds later. What the agent writes into shared data comes back to your Mac, and keys never do. So the server holds nothing that you can't replace, except work you haven't pushed. `./sleipnr files` changes the choice.

**You can go back to an earlier day.** If you want, AWS copies the server's disk every night, encrypted and in your own account. `./sleipnr restore` puts one of the last 7 copies back.

`./sleipnr add` brings another project later, `./sleipnr status` shows what is done, and `./sleipnr remove` deletes everything again.

**[The setup guide](infra/README.md)** says what you need and what it costs, and covers daily use and common problems.

**A coding agent can guide you.** Open this folder in it and ask for the `sleipnr-setup` skill: `/sleipnr-setup` in Claude Code, `$sleipnr-setup` in Codex. If your agent doesn't know skills, ask it to follow [this file](.agents/skills/sleipnr-setup/SKILL.md). It tells you what comes next and helps when a step stops. You still sign in and enter keys yourself.

## Work on the code

You need [uv](https://docs.astral.sh/uv/) and [Go](https://go.dev/doc/install). They get everything else.

Sleipnr is moving from Python to Go, one part at a time. What runs on a server came first: `./sleipnr setup` builds it on your Mac and sends it there. The sync of shared files and the waking followed: the same command builds their program for your Mac in `build/`.

```bash
./check        # every check, all at the same time
./check fix    # formats the code, and solves what is easy to solve
```

The tests run offline. They never reach AWS, Tailscale or a server. Only the search for known security holes in Go asks the internet.

This repository is public. Real names, addresses and account numbers belong in `private/`, which git ignores. The project rules are in [`AGENTS.md`](AGENTS.md).
