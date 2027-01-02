# Setup guide

One command sets up a client's server, connects it to a private network, installs the software and tests the result. It runs on a Mac.

```bash
./sleipnr setup
```

- [Before you start](#before-you-start)
- [Set up a server](#set-up-a-server)
- [Bring your code](#bring-your-code)
- [Keys for GitHub](#keys-for-github)
- [Share keys and data](#share-keys-and-data)
- [Daily use](#daily-use)
- [Go back to an earlier day](#go-back-to-an-earlier-day)
- [Change something](#change-something)
- [Remove a server](#remove-a-server)
- [Single commands](#single-commands)
- [Config files](#config-files)
- [What each file does](#what-each-file-does)
- [How it protects you](#how-it-protects-you)
- [When something goes wrong](#when-something-goes-wrong)

Run every command from the root of the repository.

## Before you start

You need:

- a Mac with [Homebrew](https://brew.sh), and an iPhone. Both use the same Apple account, because iCloud brings the wake shortcut to the iPhone
- an AWS account on the paid plan, because the free plan doesn't include this type of server
- a tailnet in which you are an owner or admin. The client owns it and invites you
- a Claude subscription

The wizard offers to install the AWS CLI, Tailscale and Rex if they are missing.

**Time:** about half an hour the first time.

**Cost** in Stockholm on 23 December 2026, before VAT: about $20 a month for 8 hours on 22 days, and about $61 if the server never stops. A paused server costs only its disk, about $6.70 a month. Nightly copies of the disk are extra, about $2 a month for 40 GB of copies and $5 for 100 GB. They also hold what you deleted, so they are bigger than your files. The wizard shows the current price and asks before it creates anything that costs money.

If your AWS project has a spend limit, keep it above what the server can cost in a month. Shortly before the limit is reached, AWS refuses to start servers, so a paused one stays off.

## Set up a server

| Command | What it does |
|---|---|
| `./sleipnr setup` | Goes through every step and skips what is already done |
| `./sleipnr add` | Asks for more code, for a new project or for one that is there, and then does the same |
| `./sleipnr files` | Asks again which [keys and data](#share-keys-and-data) are shared, and then does the same |
| `./sleipnr restore` | Puts an [earlier copy of the disk](#go-back-to-an-earlier-day) back, and then does the same |
| `./sleipnr status` | Shows the same steps and changes nothing |
| `./sleipnr remove` | [Deletes the server](#remove-a-server) and everything around it |

The first run asks for a name for the server. The examples here use `dev1`. Put the name behind the command if you have more than one server, as in `./sleipnr setup dev1`.

**Stop and continue whenever you like.** Press Ctrl-C to stop. The next run looks at what is really there and continues at the first step that isn't done.

Use a normal terminal, such as Terminal. The step for Claude shows a token on the screen, and Rex and coding agents save what their terminals show.

What needs you appears in a frame called **Your turn**, and questions are yellow. The wizard does the rest:

| Step | Your part |
|---|---|
| Tools on this Mac, Your answers | Answer the questions. For [your code](#bring-your-code), have the folder or the Git address of each project ready |
| AWS sign-in, AWS roles | Sign in |
| Your devices | Turn on Tailscale on the Mac and the iPhone |
| Tailscale key | Create an access token that lasts 1 day, and paste it. The wizard makes its own limited key with it, then deletes the token |
| Network rules | Read the changes and say yes |
| The server | Read the price and say yes. **AWS charges from here on** |
| Awake | Say yes if the server has gone to sleep in the meantime |
| Joining your network | On the page that opens, sign in and click **Connect** |
| Software | Confirm your Tailscale sign-in. That lasts 12 hours |
| Projects | On the page that opens, click **Connect**, once per project |
| Your code | Nothing |
| GitHub keys | Create a [key for each repository](#keys-for-github) on GitHub's page, and paste it. It lasts 90 days |
| Shared files | The first time, allow this Mac to exchange them without asking you every 12 hours |
| Claude | Approve, then copy the token and paste it where it asks, once per project. It lasts a year |
| Rex on this Mac | Once per project: the wizard opens Rex's **Add Remote Host** window and copies the address. Paste it and confirm. The first time, macOS asks whether your terminal may control Rex: click **Allow**. Turn **Remote Control** off if the wizard asks |
| Rex on your iPhone | Scan the code, open the project and leave Rex open. Turn **Remote Control** off if the wizard asks |
| Waking from the Mac | Nothing |
| The iPhone shortcut | Click **Add Shortcut** |
| The iPhone automation | Follow the list of taps, once per iPhone |
| Nightly copies | Read the price, and say whether you want them |

At the end, the wizard tests everything and says whether the server is ready.

> **The network rules replace all access rules of the tailnet.** Anything they don't list is blocked afterwards, including connections between your own devices. From then on, new devices wait for your approval.

When macOS asks for the Tailscale key, choose **Allow**, never **Always Allow**, or any program on the Mac could use it.

When iOS asks about **Sleipnr Wake**, choose **Always Allow**. That question shows the secrets of your servers, so never share a picture of it.

## Bring your code

The wizard asks where the code of each project is. Drag its folder from the Finder into the window, paste a Git address, or press Enter to start empty. Repositories that belong together can go to the same project. Each gets a folder of its own in `~/work`.

| From | What comes along |
|---|---|
| A folder with a Git repository | All branches and tags, and the files as they are now, also changes you haven't committed. Files that Git ignores [only if you share them](#share-keys-and-data) |
| A folder without Git | Everything in it |
| A Git address | All branches and tags |

- **Each project has its own GitHub account,** because you can have one for each client. The wizard looks which of the accounts in GitHub's own command, `gh`, can change the code, and asks you only if there is more than one. It doesn't matter which one `gh` uses at that moment. All private code of a project has to open with the same account, so code of another client goes into another project. Add an account with `gh auth login`.
- **Commits on the server** carry the name of that account and an email address. The wizard suggests GitHub's own address for the account, which hides yours, or what the folder on your Mac uses if that is special. Commits and pull requests don't mention Claude. To change that for a project, edit `attribution` in `~/.claude/settings.json` on the server, or in the settings of the repository: `setup` leaves your choice alone.
- **The server needs no key for this.** Your Mac opens the repository with your own sign-in and sends it over the private network. What the agent does on GitHub later needs a [key](#keys-for-github).
- **Some things stay here:** stashes, hooks and the settings of the repository, except the name and email for commits. Submodules arrive as empty folders, and a repository inside another one as plain files.
- **It happens once.** A folder that is already on the server is never changed, except for the name and email of new commits. From then on, the two copies are separate, so move work between them with Git.
- **Installing the project's tools** is up to you or the agent, in the project's own account.

## Keys for GitHub

An agent pushes its branches and opens pull requests through a gatekeeper on the server. The gatekeeper holds the key, and the agent never sees it. [How it protects you](#how-it-protects-you) says what the agent may do.

For each repository on GitHub, the wizard opens GitHub's page for a new key and fills in everything but the repository:

1. Check that you are signed in with the project's account. Your browser may use another one.
2. Under **Repository access**, choose **Only select repositories** and the one that the wizard names.
3. Click **Generate token**, copy the key, and paste it into the wizard's window. It stays hidden. Never paste it anywhere else.

The wizard asks GitHub what the key opens before it saves it. It refuses a key of another account and one that can't change the repository, and warns you if the key opens other private repositories too. Then it tries the connection from the project.

- **Keys last 90 days.** `./sleipnr status` shows the last day. After it, the agent gets told that the key has to be replaced, and `./sleipnr setup` asks you for a new one.
- **Some repositories take no limited key,** such as one of somebody else that you were invited to, or of an organization that forbids them. Press Enter without a key and choose `gh`. The gatekeeper then holds the sign-in that `gh` on this Mac has. It opens everything that this account can reach, so take it only if there is no other way. Sign-ins from newer versions of `gh` last only a few hours, and the wizard refuses those. `gh auth login --no-expiring` makes one that lasts.
- **An organization may have to approve the key first.** Keep it in your password manager until then, and choose `none` for now.
- **You can go on without a key.** Choose `none`. The wizard remembers it as `without_key` in `private/dev1.json`. Take that out to be asked again.
- **Your email address:** when GitHub tests a pull request, it makes a commit in your name. Everyone can see that address in a public repository, unless **Keep my email addresses private** is on in your [email settings](https://github.com/settings/emails).

## Share keys and data

Git ignores files such as `.env` and local data, so the code arrives without them. The wizard lists them and marks what the project probably needs. Press Enter to share the marked ones, or type other names. `./sleipnr files` changes the choice later.

**Each repository shares files of its own,** also if several are in the same project. The `.env` of `app` arrives as `~/work/app/.env`, and the repository next to it doesn't get it. The agent of that project can open both.

If you gave a Git address, the wizard also asks what this Mac has for the project. Drag one of these into the window:

- **The project's folder,** to choose from the list. Its name doesn't matter. The wizard compares the address that Git keeps in it, refuses a copy of another project, and asks you if there is no address.
- **Only a file, such as `.env`,** from any folder. Several at once are fine if they are in one folder. A file inside a copy of the project keeps its place, so `web/.env` arrives as `web/.env`. Any other file arrives at the top of the project, under its own name. Such a file only goes to the server, whatever it is. The wizard refuses it if Git already keeps a file with that name at the address, because an agent could then publish your version with the code.

**A folder next to the code** can be shared too, for data that isn't inside a repository there, or that has a private history of its own. Run `./sleipnr files`, choose "folders next to the code", and drag it in. `/Users/me/research/lists` arrives as `~/work/lists`, whole and both ways, but without its hidden files. Its Git history stays on the Mac: what the agent changes appears there as a change that you can look at and commit. On both sides the folder should be in the same place next to the code, so that a setting such as `DATA_DIR=../lists` works on both. Leave out folders with programs that you start on this Mac, because the agent can change every file in it.

| | Keys and hidden files | Data that only goes to the server | Other files |
|---|---|---|---|
| Direction | Only from the Mac to the server | The same | Both ways |
| You change it | The server has it within seconds, or when it wakes | The same, once no program here is writing it any more | Within seconds, or when it wakes |
| The agent changes it | Your version replaces it | It stays there until your next version replaces it | It comes back to the Mac |
| Both changed it | Your version counts | Your version counts | Your version counts, and the other one is kept. A notification tells you |

**A database that a program on your Mac keeps up to date** should only go to the server. The wizard asks which of your data that is, and takes everything with a file over 50 MB for it by itself. Your Mac stays in charge, and the agent works with a copy:

- **The server never gets a half-written one.** A new version leaves the Mac when nothing has changed in it for a minute and no program has it open for writing. If a program never closes it, 10 minutes without a change are enough. A folder waits as a whole.
- **What the agent writes into it is gone with the next version.** To keep something, let the agent write it to another file.
- **A program on the server that has it open** goes on with the old version until it opens the file again.
- **Choose it from the project's folder.** A file that you drag in by itself doesn't wait for a program to finish.

- **The agent can read everything you share.** Share only what the project needs. Better still, give the server a key of its own with fewer rights: save it as `.env.sleipnr` next to `.env`, and the server gets it as its `.env`. Add that name to `.gitignore`. If you delete it later, the full key isn't sent in its place until you run `./sleipnr files`. This works for a key that you share by its own name, not for one inside a shared folder.
- **Old versions stay for 30 days** in `private/shared/dev1/`, when a file here is replaced or deleted by a change on the server.
- **Deleting** a file inside a shared folder deletes it on the other side too. If a whole shared file or folder is gone on one side, it comes back from the other. Only a key is different: if you delete your `.env` here, the server keeps its own until you delete it there.
- **Limits:** 5,000 files and 500 MB per project, and 50 MB per file. A file that only goes to the server can have 200 MB. Leave out what can be made again: programs that were installed for the Mac don't run on the server. To share only a part of a large folder, type the way to it, such as `data/prices`.
- **Some things never come back to the Mac:** programs, hidden files, links, and kinds of files that the shared folder didn't have before. A notification says so. Move those with Git. If you change such a file here too, yours isn't sent either, because it would replace the only copy of the other one.
- **A link pauses the sync.** If a shared file or folder becomes a link on one side, nothing behind it is changed or deleted until it is a file or folder again. A notification says so.
- **What is suggested:** files up to 1 MB, and folders up to 1 MB that don't look like a tool's cache. A project can say it itself with a [`.worktreeinclude`](https://code.claude.com/docs/en/worktrees) file, which has the same rules as `.gitignore`.
- **It works while the Mac and the server are both awake.** It never wakes the server, and doesn't keep it awake.
- **A new server gets everything again** during setup. `./sleipnr remove` first fetches the last changes, if the server is awake.
- **One Mac only.** Two Macs that share with the same server would overwrite each other's files.

## Daily use

Open Rex on the Mac or the iPhone. If the server sleeps, that wakes it. It is ready after about 20 seconds, and Rex reconnects by itself.

**The server pauses itself** after 60 minutes without work. Work means that a terminal had input or output, or that the projects used more than 10% of one processor core. If nobody uses it after a start, for example because you only read an old conversation, it pauses after 15 minutes. Files stay, but running programs are closed. Starting it again took 14 to 24 seconds in our tests, and the projects were back on the tailnet without a new sign-in. Rex then reopens its tabs, and Claude Code comes back in the same conversation. Other programs, such as a dev server, have to be started again. To keep the server on while something runs quietly, open `server.py shell` as `ubuntu` and run `sudo touch /etc/sleipnr/keep-on`. Delete that file afterwards. `check` fails while it exists.

Opening Rex just to read an old conversation also wakes the server.

**Start Claude in a project folder,** such as one in `~/work`, and not in the home folder. In the home folder Claude asks **Trust this folder?** at every start, and Rex only reopens a conversation after somebody answered.

**Open a project's site on your Mac.** If p1 runs a site on port 3000, this opens it in your browser as `localhost:3000`, until you press Ctrl-C. Put the name of your tailnet in the address:

```bash
"/Applications/Rex.app/Contents/Helpers/Rex Server.rex/Contents/MacOS/rex" \
  -S https://dev1-p1.YOUR-TAILNET.ts.net forward open --port 3000 3000
```

`--port` is the port on your Mac. Choose another one if two projects use the same port.

**Run something at fixed times:** use systemd timers in the project's account (`systemctl --user`). Projects can't use cron, because it runs programs outside the project's network.

**If you lose the iPhone:** remove it from your Apple account and from the tailnet. Then run `go run ./cmd/sleipnr wake renew private/dev1.json`. The old secret stops working at once, the Mac uses the new one by itself, and iCloud brings it to your next iPhone. There, `./sleipnr setup` doesn't notice that the automation is missing, so create it as before: Shortcuts, **Automation**, **App**, Rex, **Is Opened**, **Run Immediately**, **Sleipnr Wake**.

## Go back to an earlier day

If you said yes to **Nightly copies**, AWS copies the server's disk every night and keeps the last 7 copies. That also saves what was never pushed. `./sleipnr status` says from when the last copy is, and shows a problem if there is none from the last 2 days.

```bash
./sleipnr restore dev1
```

You choose a copy and type the server's name. The whole server then goes back to that moment: files, commits, conversations, software and keys, of all projects. Its name and addresses stay. Afterwards the wizard goes through the setup, which brings the software up to date and asks for keys that don't work any more.

- **You can undo it.** Before anything is replaced, AWS copies the disk as it is now. That copy is on the list the next time.
- **Shared files on your Mac stay as they are,** and go to the server again. A shared file that you deleted since then comes back.
- **It is slow at first,** because AWS fetches the disk piece by piece when something reads it.
- **It also helps if the server doesn't start any more.** It doesn't help after `remove`: a copy can only go back into the server that it came from. To get at the files of a copy that you kept, make a volume from it in the AWS console and attach that to another server in the same zone.

A copy holds everything on the server, also its keys. It is encrypted and stays in your AWS account. A key that you replace is still in the copies for up to 7 days, so delete a leaked one where it was made.

## Change something

- **Add a project, or more code:** run `./sleipnr add`. New projects are called `p2`, `p3` and so on, because device names can end up in public certificate logs.
- **A repository has a new name or address:** change `place` in `private/dev1.json`, then run `./sleipnr setup`. The code arrives in a new folder with the new name. The old folder stays on the server, so look for unsaved work there before you delete it.
- **Another GitHub account or email address for a project:** change it under `github` in `private/dev1.json`, or take the project out there to be asked again. Then run `./sleipnr setup`. Commits that are already made keep their author, and another account needs new keys.
- **Replace a key for GitHub:** delete the old one on [GitHub's page](https://github.com/settings/personal-access-tokens), then run `./sleipnr setup`. It notices that the key doesn't work any more, and asks for a new one.
- **A project's own tools,** such as languages and package managers, are not part of the setup. Each project installs what it needs in its own home, without admin rights. Ubuntu packages and Docker need those rights, so they don't work yet.
- **Upgrade Rex and Claude Code:** run `uv run infra/server.py setup private/dev1.json`. It always installs the newest release of both. Claude Code comes from the `latest` channel, because `stable` is about a week behind and can lack the newest models. A Rex that is already running keeps its version until the server pauses or restarts, because restarting Rex closes its programs. No version is written in the code, because Rex offers only its newest one. `check` shows what is installed and whether an update is available.
- **Security updates** need nothing from you. Once a day, within a few minutes after a start, the server looks for them and installs them. That covers Ubuntu and Tailscale. A new server gets its first ones on the next day. An update of Ubuntu's kernel counts from the next pause and start on. A new Tailscale cuts off open terminals of `server.py shell` for a moment, but not Rex, which has its own connection. To change this, see [`60sleipnr`](../internal/setup/files/server/etc/apt/apt.conf.d/60sleipnr).
- **Change how projects are kept apart:** change [`network.sh`](scripts/network.sh) or the settings in [`internal/setup/files`](../internal/setup/files) and run `server.py setup`. A running project gets most of it only after the next pause and start, so `check` can fail until then.
- **Get a larger or smaller server:** change `instance_type` in `private/dev1.json`, then run `server.py plan` and `server.py apply`. The wizard doesn't do this by itself, because AWS restarts the server.
- **Change the first-boot script** in [`server.yaml`](aws/server.yaml): it runs once, so only new servers get the change. Applying it to an existing server still restarts that server.
- **Change when the server pauses:** change [`idle.conf`](../internal/setup/files/server/etc/sleipnr/idle.conf) and run `./sleipnr setup`. The server keeps running.
- **Start or stop the nightly copies:** set `nightly_copies` in `private/dev1.json` to `true` or `false`, then run `./sleipnr setup`. Stopping also deletes the copies, after a yes.
- **Never change `image` or `disk_gib` of an existing server.** AWS would replace the server and wipe its disk. `plan` warns about this, and the stack policy makes AWS refuse it.

## Remove a server

> **This deletes the server, its disk and all work on it.** Push your work first. There is no undo.

```bash
./sleipnr remove dev1
```

First it lists the work that exists only on the server: changed files, commits that were never pushed, stashes and files outside a repository. The server has to run for that, so the wizard offers to start it. Files that Git ignores are not on the list. If there are [copies of the disk](#go-back-to-an-earlier-day), it asks whether the newest one should stay.

Then it lists what it will delete, and starts only after you type the server's name. At the end it lists what only you can remove, such as the shortcut on the iPhone. If you set up the same server again, you can leave those: `setup` uses them again, and deletes its old key in Tailscale. There are two exceptions. A Tailscale key that no longer works: then the list starts with the devices, and an old device blocks the next server with the same name. And the keys for GitHub: nobody can read them any more, but GitHub still accepts them, so delete them there.

The AWS account and the tailnet stay. The config files move to a backup folder in `private/`.

## Single commands

The wizard uses the same code as these commands. They are for daily changes, and for finding out why something doesn't work. Start each with `uv run infra/`, and give it a config file, as in `uv run infra/server.py plan private/dev1.json`. Those with `go run` or `build/` are complete as they are: start them in the root of this repository.

| Command | What it does | Changes something? |
|---|---|---|
| `server.py plan` | Shows what AWS would change | No. It makes a draft in AWS and deletes it again |
| `server.py apply` | Creates or updates the server | Yes, and AWS charges for it |
| `server.py join` | Connects a new server to the tailnet | Yes, once |
| `server.py setup` | Installs or upgrades the software, adds missing project accounts, gives each its own network and starts its Rex | Yes |
| `server.py connect` | Connects each project's Rex to the tailnet and prints its address. Skips projects that are already online | Yes, once per project |
| `server.py check` | Tests the firewall, the network, the accounts, the software, the security updates, the connection to each project and that the projects are kept apart. Shows available updates | No |
| `server.py start` | Starts a paused server | Yes, and AWS charges for it |
| `server.py stop` | Pauses the server and closes everything that runs on it | Yes |
| `server.py shell` | Opens a terminal on the server, as `p1` or as `ubuntu`: `server.py shell private/dev1.json p1`. As `p1` you are in the project's network, so its `localhost` works. Plain `ssh` doesn't do that, and stops working after the server was built again | No |
| `go run ./cmd/sleipnr files once` | Syncs a project's shared files now, and says what is the same: `go run ./cmd/sleipnr files once private/dev1.json p1` | Yes, the shared files |
| `go run ./cmd/sleipnr files compare` | Only says what is the same | No |
| `go run ./cmd/sleipnr files watch` | Goes on syncing until Ctrl-C. macOS runs this in the background | Yes, the shared files |
| `go run ./cmd/sleipnr wake plan` | Shows what AWS would change for waking the server: `go run ./cmd/sleipnr wake plan private/dev1.json` | No. It makes a draft in AWS and deletes it again |
| `go run ./cmd/sleipnr wake apply` | Creates or updates the wake function in AWS | Yes |
| `go run ./cmd/sleipnr wake renew` | The same with a new secret. The old one stops working | Yes |
| `build/sleipnr wake watch` | From now on, wakes the server when Rex opens on this Mac. It needs the program that the wizard built, because `go run` deletes its own | Yes, on the Mac |
| `go run ./cmd/sleipnr wake unwatch` | Stops doing that | Yes, on the Mac |
| `go run ./cmd/sleipnr wake phone` | Updates the list that the iPhone reads, and offers the shortcut if it is missing | Yes, in iCloud |
| `go run ./cmd/sleipnr wake now` | Wakes the server | Yes, and AWS charges for the server |
| `go run ./cmd/sleipnr tailnet show` | Prints the network rules, without using the key: `go run ./cmd/sleipnr tailnet show private/dev1.json` | No |
| `go run ./cmd/sleipnr tailnet plan` | Compares the rules with Tailscale | No |
| `go run ./cmd/sleipnr tailnet apply` | Makes Tailscale match the rules | Yes |

Each can be run again at any time. For a new server without the wizard, run `server.py apply`, `join`, `setup` and `connect` in this order. Put the addresses that `connect` prints into `private/dev1.tailnet.json`, then run `go run ./cmd/sleipnr tailnet apply private/dev1.json` and `server.py check`.

`server.py apply` and the `wake` commands `plan`, `apply` and `renew` use your full sign-in or a role made from it, so run `aws login --profile MY_PROFILE` first if it has expired.

## Config files

The wizard writes both. They hold real values, so they stay in `private/`. That folder isn't in git: keep a backup of your own.

**`private/dev1.json`**, one per server, as in [this example](server.example.json):

| Field | Meaning |
|---|---|
| `name` | Name of the server on the tailnet, such as `personal`: lowercase letters, digits and hyphens. Anyone can look it up in the public lists of HTTPS certificates, so don't use a client's name. The AWS stack is called `sleipnr-` plus this name. A new name means a new server |
| `profile` | AWS profile for the daily work, normally the limited `sleipnr-deploy` |
| `admin_profile` | Your full AWS profile. Only what creates a role needs it, and what deletes or puts back a copy of the disk |
| `region` | AWS region, such as `eu-north-1` |
| `image` | ID of the Ubuntu ARM image, now 26.04 LTS. The wizard looks it up once. Never change it: that would replace the server and its disk |
| `instance_type` | A `t4g` type. The roles allow `t4g.small` to `t4g.xlarge` |
| `disk_gib` | Size of the disk, at least 20. Never change it for an existing server |
| `projects` | Project accounts on the server: `p1`, `p2` and so on |
| `github` | The GitHub account of each project, and the author of its commits, as in `{"p1": {"login": "me", "name": "Me", "email": "me@example.com"}}`. `"p1": "none"` means that you were asked, and it has none |
| `nightly_copies` | Whether AWS [copies the disk every night](#go-back-to-an-earlier-day). Without it, the wizard asks |
| `sources` | The code of each project, as in `{"p1": [{"place": "/Users/me/app", "private_files": [".env"], "shared_files": ["notes"]}]}`. `place` is a folder or a Git address. With an address, `folder` is the copy on this Mac that has the shared files. `private_files` only go to the server, and `shared_files` go both ways. `copied_files` only go to the server too, but the agent may change its copy until your next version arrives. A folder with `"shared_files": ["."]` is no code: it is shared as a whole, next to the code. `"without_key": true` means that you were asked for a [key](#keys-for-github), and it has none |

**`private/dev1.tailnet.json`**, the network around it, as in [this example](tailnet.example.json):

| Field | Meaning |
|---|---|
| `keychain` | Name of the Tailscale key in the macOS Keychain |
| `login` | Your Tailscale login |
| `mac`, `phone` | Their Tailscale addresses, which start with `100.` |
| `projects` | Address of each project's Rex device. The wizard fills it in |
| `tested_file_accounts` | Projects whose files this Mac may exchange without your confirmation. The wizard adds one only after its tests passed, so never do it by hand |

## What each file does

[`sleipnr`](../sleipnr) in the root starts the wizard. The commands are in this folder, and each prints its help when you run it without arguments. The first lines of every file say what it does.

| Place | What is there |
|---|---|
| [`wizard.py`](wizard.py), [`steps/`](steps/) | The wizard, and its steps grouped by what they set up |
| [`server.py`](server.py) | The single commands for the server |
| [`sleipnr`](../cmd/sleipnr) | The program for the Mac, which will take over more of this folder. So far, it syncs shared files, wakes the server and sets the network rules. The wizard builds it with Go in `build/` |
| [`lib/`](lib/) | What the wizard and the commands share, one job per file |
| [`aws/server.yaml`](aws/server.yaml) | The network, firewall, server and disk, and the first-boot script |
| [`aws/wake.yaml`](aws/wake.yaml), [`aws/wake_function.py`](aws/wake_function.py) | The function that wakes the server, and its address |
| [`aws/disk_copies.yaml`](aws/disk_copies.yaml) | The schedule that copies the disk every night, and its role |
| [`aws/access.yaml`](aws/access.yaml) | The two limited roles |
| [`aws/stack-policy.json`](aws/stack-policy.json) | Stops an update from replacing or deleting the server |
| [`scripts/network.sh`](scripts/network.sh) | Runs on the server: gives each project its own network |
| [`scripts/idle.sh`](scripts/idle.sh) | Runs on the server: pauses it when nobody works |
| [`scripts/claude_login.sh`](scripts/claude_login.sh) | Runs on the server: saves a project's Claude token without showing it |
| [`scripts/unpack.sh`](scripts/unpack.sh) | Runs on the server: puts your code into `~/work` of a project |
| [`scripts/share.sh`](scripts/share.sh) | Runs on the server: saves which files a project shares |
| [`scripts/unsaved_work.sh`](scripts/unsaved_work.sh) | Runs on the server, in a project's account: lists the work that exists only there |
| [`scripts/look.sh`](scripts/look.sh) | Runs on the server: tells the wizard what is already set up |
| [`scripts/github.sh`](scripts/github.sh) | Runs on the server: says which repositories on GitHub a project may use, and saves a key for one of them |
| [`scripts/look_at_keys.sh`](scripts/look_at_keys.sh) | Runs on the server: tells the wizard whether these keys still work |
| [`sleipnr-server`](../cmd/sleipnr-server) | Runs on the server: lets agents push to GitHub and open pull requests without having the key. [`rules.go`](../internal/gate/rules.go) says what they may do. The Mac builds it with Go |
| [`internal/mac/wake`](../internal/mac/wake) | Wakes the server when Rex opens on the Mac, and prepares the iPhone to do the same. It is a part of the program for the Mac |
| [`internal/mac/tailnet`](../internal/mac/tailnet), [`internal/mac/tailscale`](../internal/mac/tailscale) | The [network rules](../internal/mac/tailnet/rules.go), and what compares them with Tailscale, approves devices and makes the key. They are a part of that program too |
| [`internal/mac/filesync`](../internal/mac/filesync) | Keeps shared files the same on the Mac and on the server. It is a part of that program, and decides what may come back to the Mac |
| [`internal/exchange`](../internal/exchange) | Runs on the server, in the project's account: reads and writes its shared files. It is a part of the same program, and so is `file-door`, the only thing a project's file account can do, which is to reach that exchange |
| [`internal/setup`](../internal/setup) | Runs on the server: installs the software and prepares the accounts. It is a part of the same program, which the Mac sends there for each setup. [`files`](../internal/setup/files) has the settings that the server gets |
| [`internal/check`](../internal/check) | Runs on the server: the tests. They are a part of that program too. `server.py check` sends it there each time and deletes it afterwards |

## How it protects you

- **No open door.** The firewall has no inbound rule, and ordinary SSH is off. So is the agent that Amazon puts on its images, which could open a terminal for anyone with your full AWS sign-in. The only way in is Tailscale. If that ever breaks on a server, go back to an [earlier copy](#go-back-to-an-earlier-day) or build a new one.
- **Limited AWS access.** `sleipnr-deploy` can only manage Sleipnr servers. `sleipnr-build`, which CloudFormation uses, can't open the firewall or give a server AWS credentials.
- **Copies stay closed.** The role that copies the disk can only do that, and delete old copies of this server. Neither of the two limited roles can read, share, delete or put back a copy: that takes your full sign-in.
- **Waking can only start.** The wake function may start one server, and nothing else in AWS. Its address is public, so it refuses everyone who doesn't know the secret. AWS only has the secret's hash. The secret is in the Mac's Keychain, and in a list in your iCloud Drive that the shortcut reads. Someone who steals it can cost you server hours, but can't get into the server. AWS keeps a log of the starts for 30 days.
- **Rules with tests.** The network rules carry their own tests. Tailscale runs them before it accepts a change, and refuses the change if one fails.
- **No overwriting.** `tailnet apply` stops if someone changed the rules after it read them.
- **Only expected devices.** The wizard approves a device only if it appeared after the step began and has the right name and owner or tag. Anything else stops it.
- **A limited key.** The wizard's Tailscale key can change the rules and approve devices, but it can't invite people or create sign-in keys. It is in the Keychain, and macOS asks once per run of the wizard, and again if that takes longer than 50 minutes.
- **Your Claude token stays with you.** The wizard never sees it. You paste it into a program on the server.
- **Your code comes without your keys.** A sign-in that is part of a Git address or of a repository's settings never leaves the Mac. Ignored files leave it only if you share them.
- **Shared files stay between your Mac and the server.** No other company stores them. Each project has an account that can only exchange the files on its list, and only the admin's account can change that list. This Mac uses it without your confirmation, so the wizard first tests that it refuses commands, terminals, tunnels and copying other files. `check` tests it again.
- **An agent can't use shared files to reach your Mac.** The Mac doesn't trust what comes back: it takes no programs, hidden files, links or new kinds of files, and nothing that arrives can be started. Still, treat a returned file like anything an agent wrote.
- **A gatekeeper holds the keys for GitHub.** Each project has its own, in an account that the project can't enter. An agent can push only to branches that start with `agent/`. It can't merge a pull request, or change what GitHub runs by itself, in `.github/workflows`. Before a new branch goes to a public repository, you get asked. The gatekeeper refuses a private file there, also a whole copy with another name: only you can publish it, from your Mac. It can't notice a single key that was pasted into other code. The gatekeeper sees none of the server except a short list of files, and reaches the internet but not the server, the tailnet or AWS's facts. `check` tests that the project can't read the keys. Each limited key opens one repository, so even a stolen one opens nothing else.
- **Known sources.** Rex and Claude Code come from their makers' signed package sources. `setup` stops if a signing key isn't the one written in the script.
- **Programs stay private.** A project sees only its own running programs, not those of the other projects or of the server. Their arguments can hold a password.
- **Networks stay private.** Each project has its own network with its own `localhost`, so two projects can both run a site on port 3000, and neither can open the other's. A project reaches the internet, but not the server, another project, the tailnet or AWS's facts about the server. Rex still opens a project's site as `localhost` on your Mac.
- **No way around that network.** Projects can't use cron, which runs programs outside of it, or the server's own Tailscale, which makes connections for whoever asks. If a project's network can't start, its programs don't start either.
- **Known server.** SSH only accepts the host keys that Tailscale reports for the server.
- **Tailscale's sign-in links stay with you.** They open in the browser. The wizard takes a link only from Tailscale itself, before the server has let this Mac in, so an agent there can't make it open one. Your own terminal also shows the link, in case you close the page. Rex and coding agents save what they show, so there it stays hidden. Whoever has a link could use it until you do, so leave it out of screenshots.
- **The server updates itself.** Security updates of Ubuntu and new versions of Tailscale install themselves once a day. `check` fails if that is switched off, or if it last worked more than 3 days ago. No other maker can install something here without you: Rex and Claude Code only change when you run `setup`.
- **Your devices stay yours.** `check` fails if a project can control a connected Rex app.
- **Tests that can't run count as failed.** The one exception is a Rex app that isn't connected: `check` can't test it, and says so if Rex still lists it.

## When something goes wrong

Run `./sleipnr status` first. It shows which step isn't done, and why.

| Message or problem | What to do |
|---|---|
| The Tailscale key was refused, or `may not do this` | Run `./sleipnr setup`. It makes a new key and deletes the old one |
| `the Keychain did not open` | You chose **Deny**, or the Keychain is locked. Run the same command again and choose **Allow** |
| `the Keychain has no key named` | The key is gone. Run `./sleipnr setup` |
| `The rules changed since they were read` | Someone else edited them. Run it again, and read the changes before you say yes |
| `is paused or offline. Run start first.` | Open Rex, or run `server.py start`. If AWS refuses, check the spend limit |
| `The tailnet has a dev1 that is offline` | An old server with this name is still listed. If you removed that server, delete its device on the [Machines page](https://login.tailscale.com/admin/machines) |
| `A device called … asks to join, but … was expected` | Nothing was approved. Look at the device on the Machines page. If you don't know it, remove it |
| `dev1-p1 is not on the tailnet. Run connect.` | Run `./sleipnr setup`. This happens if the server paused before the sign-in was finished |
| `Git on this Mac can't open …` | Check the address. If the repository is private, sign in to it first, on GitHub with `gh auth login`. Or clone it yourself and enter the folder |
| `Not asked yet: which GitHub account …` | The server is from before the wizard asked this. Run `./sleipnr setup` |
| `This Mac isn't signed in to GitHub as …` | Run `gh auth login` and sign in with that account. Your other accounts stay signed in |
| `… uses the GitHub account …, which can't open …` | This code belongs to another account. Run `./sleipnr add` again and choose a new project for it |
| `The key for … : …` | The reason is behind it. Run `./sleipnr setup`, which asks for a [new key](#keys-for-github) |
| `The key was not saved, because it doesn't open …` | On GitHub, the key needs **Only select repositories** with this repository. You can change that without making a new key. If an organization owns the repository, somebody there may have to approve the key first |
| `The key is saved, but … doesn't reach …` | GitHub accepts the key, but the way through the gatekeeper is broken. The rest of the message is what Git said. Run `server.py check` |
| A shared file doesn't arrive | Run `go run ./cmd/sleipnr files once private/dev1.json p1` and read its answer. Errors from the background are in `~/Library/Logs/sleipnr-files.log`. After moving this folder or the project's, run `./sleipnr files` again |
| `… stays on the server, because …` | The Mac doesn't take programs or new kinds of files. If you want it, move it with Git |
| `… file account does not refuse this: …` | The account can do more than it should, so it didn't get access without your confirmation. Run `./sleipnr setup` again. If it stays, don't work around it |
| `Your code` is not done any more | Its folder on the server was renamed or deleted. `setup` would bring it again from the Mac. If you don't want that, take it out of `sources` in `private/dev1.json` |
| You closed Tailscale's sign-in page | Open the link in the **Your turn** frame. If there is none, press Ctrl-C and run the same command again |
| No sign-in page opens for the server | The first-boot script failed. Read it with `aws ec2 get-console-output`. There is no other way in, so fix [`server.yaml`](aws/server.yaml), remove the server and create it again |
| `The signing key of ... changed` | Don't work around it. Check on the maker's site whether they announced a new key |
| Opening Rex on the Mac doesn't wake the server | Run `go run ./cmd/sleipnr wake now private/dev1.json` and read its answer. Errors from the background are in `~/Library/Logs/sleipnr-wake.log`. After moving this folder, run `./sleipnr setup` again |
| Opening Rex on the iPhone doesn't wake the server | Tap **Sleipnr Wake** in the Shortcuts app and read its answer. After a change, iCloud can take a few minutes: wait and tap it again |
| Waking says `Refused.` | The secret is old. Run `go run ./cmd/sleipnr wake phone private/dev1.json`, wait a few minutes and tap **Sleipnr Wake** on the iPhone |
| `The security token included in the request is invalid` | Your sign-in is too old for CloudFormation, although simple commands still work. The wizard signs in again by itself. For a single command, run `aws login --profile MY_PROFILE` first |
| `REMOTE HOST IDENTIFICATION HAS CHANGED` | You used plain `ssh`, and this Mac remembers the server from before it was built again. Use `server.py shell`, which asks Tailscale for the server's identity |
| `FAIL  p1 sees only its own programs`, or `p1's sites open only in p1` | `setup` leaves a running Rex alone, so it still has its old settings. Run `server.py stop` and then `server.py start` |
| `FAIL  it looked for updates in the last 3 days`, or `its updates worked` | Leave the server on for 15 minutes and run `server.py check` again. If it still fails, open `server.py shell` as `ubuntu` and run `journalctl -u apt-daily -u apt-daily-upgrade` |
| Rex doesn't start for a project | Its services wait for its network. Open `server.py shell` as `ubuntu` and run `systemctl status sleipnr-network@p1` |
| Claude doesn't come back after a pause | It probably waited at **Trust this folder?**, as described under [Daily use](#daily-use). The conversation is saved: run `claude --resume` to choose it |
| `AWS should copy the disk every night, but didn't` | Look at the schedule in the AWS console, under EC2, **Lifecycle Manager**. If its role was changed, delete the stack `copies-dev1` and run `./sleipnr setup` |
| `AWS could not put the copy back` | The server keeps the disk it had. Run `./sleipnr restore` again, perhaps with another copy. If you leave it, run `./sleipnr setup`, which also syncs your shared files again |
| The server never pauses | Open `server.py shell` as `ubuntu` and run `journalctl -u sleipnr-idle`. Look for a `keep-on` file or an open terminal |
