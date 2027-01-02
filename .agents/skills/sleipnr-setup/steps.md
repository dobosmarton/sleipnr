# The wizard's steps

One heading per step, in the wizard's order and with the name it shows. Read only the steps that aren't done yet.

What the pilot needs before the first step: a Mac and an iPhone, an AWS account that may be charged, a Tailscale account, and a Claude subscription, because Claude Code is the agent that runs on the server. For a client's server, the client owns the AWS account and the tailnet, and invites the pilot.

## Tools on this Mac

Installs what is missing with Homebrew, after a yes. Go is one of them: it builds the program that runs on the server.

## Your answers

Name, number of projects, their code, size, region. The answers go into `private/NAME.json`. The number of projects and the size can change later. The disk and the name can't.

For each project, the pilot drags in a folder or pastes a Git address. After an address, the wizard also asks for what Git ignores: the pilot drags in their copy of the project, or only a file such as `.env` from any folder.

**One GitHub account per project.** The wizard takes the account in `gh` that can change the code, and asks only if there are several. Then it asks which email address the commits carry, which everyone who can see the code can see. For a client's code, ask the pilot whether the client wants a certain address. If no account fits, the pilot runs `gh auth login` in the Terminal app and signs in with the right one. "Not asked yet: which GitHub account …" on an older server means that `setup` will ask.

**Go through the ignored files together before they answer.** The marks are only a suggestion. Which of them does the project need on the server, and which hold keys or private data that the agent there could then read? For a key, suggest one with fewer rights: `.env.sleipnr` next to `.env` reaches the server as its `.env`. Never open these files yourself. What comes along otherwise is in [`infra/README.md`](../../../infra/README.md), under Bring your code.

## AWS sign-in

A page opens to sign in. A new account needs the **paid plan**, because the free plan has no such servers, and a spend limit above the server's price. AWS stops starting servers about a week before the limit would be reached, with a plain "Access Denied".

## AWS roles

Nothing to do. "The security token included in the request is invalid" means that the sign-in is too old for CloudFormation, although it works for everything else. The wizard signs in again and repeats this once.

## Your devices

The pilot turns Tailscale on, on the Mac and the iPhone, with the same account. If the Mac's Tailscale keeps going off, look for another VPN, which can switch it off.

## Tailscale key

The pilot creates an **access token** on Tailscale's Keys page, set to 1 day, and pastes it into the wizard. Only an owner, admin, IT admin or network admin can create one, and making the wizard's key takes an owner or admin.

The access token can do everything the pilot can. The wizard uses it once, to make its own limited key, and then deletes it at Tailscale. If it says that it couldn't, the pilot deletes the token on the same page right away.

macOS then asks before each use of the limited key: **Allow**, never **Always Allow**, or any program on the Mac could use it. "May not do this: …" names rights that are missing. Running `setup` makes a new key and deletes the old one.

## Network rules

**Replaces all access rules of the tailnet**, after a yes. What the new rules don't list is blocked, also between the pilot's own devices. In a tailnet that is used for other things, go through the shown changes together before the yes.

## The server

**AWS charges from here on.** The wizard shows the price and what AWS will create, and asks. "The code has changed since" is not an error: `uv run infra/server.py plan` shows the difference. Applying it to an existing server can restart or replace it, so read the plan together first.

## Awake

Only `setup` shows this step. It starts a paused server, after a yes.

## Joining your network

A page opens where the pilot signs in and then clicks **Connect**. The wizard approves only the device with the expected name and `tag:server` that appeared after that.

- **"… asks to join, but … was expected":** an unknown device is waiting. Look at it on the [Machines page](https://login.tailscale.com/admin/machines) together. Approve it only if the pilot knows what it is.
- **"… that is offline":** an old server with this name is still listed. If it was removed, the pilot deletes its device there.
- **The page was closed:** the pilot opens the link in the wizard's frame. A picture of that frame shows the link, so ask for the text around it instead.
- **No page opens:** the first-boot script failed. `aws ec2 get-console-output` shows why. The output can hold a sign-in link, so quote only the error.

## Software

Takes a few minutes. Tailscale asks the pilot once per 12 hours to confirm the sign-in in the browser. "the signing key of … changed" is a reason to stop: check on the maker's site whether they announced a new key.

"Waiting until the server has updated itself" is normal in the first minutes after a start, and can take a few minutes. A new version of Tailscale can cut off a later step for a moment: run the same command again.

"The server still has an older setup" means that this folder has newer code than the server. Nothing is broken, and `setup` brings the server up to date.

On a server that already runs, the projects keep their old settings until the next pause and start. If Final check then fails on a test about a project's programs, sites or network, run `server.py stop` and `server.py start`, after a yes: this closes everything that runs.

## Projects

One page per project, where the pilot clicks **Connect**. Each project's device belongs to the pilot and has **no tag**, unlike the server.

## Your code

Nothing to do. The Mac packs each project and sends it to `~/work`. A folder that is already there is never changed, except for the name and email of new commits. "Commits with an old name or email" means that the config has newer ones, and `setup` sets them. "Not on the server yet" on a server that worked before means that somebody renamed or deleted the folder there: ask the pilot before you have them run `setup`, which brings the old copy from the Mac again.

## GitHub keys

For each repository on GitHub, a page opens with a limited key that is filled in except for the repository. The pilot checks that the browser is signed in with the project's account, chooses **Only select repositories** and the repository, clicks **Generate token**, and pastes the key into the wizard's window. Say before this step that the key goes **only there**: a pilot has pasted it into the conversation before. It lasts 90 days, and then `setup` asks for a new one.

- **"… doesn't open …" or "may not change …":** the pilot opens the key on [GitHub's page](https://github.com/settings/personal-access-tokens), chooses the repository there, and pastes the same key again.
- **"It belongs to …":** the browser is signed in with another account. The pilot switches there and makes a new key.
- **The page doesn't offer the owner of the repository:** GitHub has no limited keys for it. The pilot presses Enter without a key and chooses `gh`, which puts their sign-in on the server. It opens everything that the account can reach, so for a client's code ask first whether the client agrees.
- **An organization has to approve the key:** the pilot keeps it in their password manager, presses Enter without a key and chooses `none`. Later they take `without_key` out of `private/NAME.json` and run `setup` again.
- **"Doesn't reach …":** the key is good, but the way through the gatekeeper isn't. `uv run infra/server.py check private/NAME.json` narrows it down.

## Shared files

Keeps the chosen files the same on the Mac and on the server, through an account per project that can do nothing else. The first time, the wizard restarts Tailscale on the server, tests that account, and asks whether this Mac may use it without the confirmation every 12 hours. "Nothing is shared" is a normal result, and `./sleipnr files` changes the choice. It also shares a whole folder next to the code, for data that isn't inside a repository there.

The wizard asks which data should **only go to the server**. That is right for a database that a program on the Mac keeps up to date: the Mac sends each finished version, and what the agent changes in its copy is replaced by the next one. The pilot chooses it from the project's folder, because a file dragged in by itself doesn't wait for the program.

- **"… does not refuse this: …":** the account can do more than it should, so the wizard didn't give it the access. Find out why. Never add the project to `tested_file_accounts` by hand.
- **"Not all files … are the same yet":** an agent or the pilot is probably writing to them. If it stays, run `go run ./cmd/sleipnr files once private/NAME.json p1`, which says what is different.
- **"… follows when no program here is writing it any more":** normal. A program on the Mac is working on this data, and the server keeps the last version until a minute after it has finished.
- **A file "isn't synced":** the reason is behind it. Most of the time it looks like a program, or is a kind of file that the folder on the Mac didn't have. If the pilot wants it, they copy it over with Git. "It is a link" pauses only what is behind the link: ask the agent to put the real file or folder back in its place.
- **Nothing arrives in the background:** read `~/Library/Logs/sleipnr-files.log`. The program runs from this folder: after moving the repository, run `setup` again.

## Claude

Per project: open the link, approve, copy the token from the window and paste it where it asks. A wide window keeps the token on one line. The token appears on the screen, so this needs the Terminal app: Rex and coding agents save what they show. The token lasts a year. The wizard sees only that a token was saved, not whether it still works.

## Rex on this Mac

The wizard first tries a harmless action on the app. If the app accepts it, the pilot turns **Remote Control** off, or an agent on the server could use the app. Then the wizard copies the address of each project that is missing and opens Rex's **Add Remote Host** window, and the pilot pastes and confirms. Rex has no command that does it all: `rex hosts add` never reaches the app, and the window takes no address from a script. Rex closes that window when another app comes to the front, and the wizard opens it again when the pilot returns to Rex. **No window opens:** macOS doesn't let the terminal control Rex. The pilot allows it in System Settings, Privacy & Security, Automation, or opens the window by hand. The step is done once the app is connected, so in `status` it is open while Rex is closed.

## Rex on your iPhone

The pilot scans the code in the Terminal and opens the project. Then the same test of Remote Control follows, and Rex must stay open for it.

## Waking from the Mac

Creates a small function in AWS and a background program on the Mac. That program runs from this folder: after moving the repository, run `setup` again. If opening Rex doesn't wake the server, read `~/Library/Logs/sleipnr-wake.log`.

## The iPhone shortcut

The Shortcuts app opens on the Mac: click **Add Shortcut**. iCloud brings it to the iPhone. Both need iCloud Drive and the same Apple account.

## The iPhone automation

Six taps that Apple lets nobody automate. The first four are once per iPhone, the last two once per server.

- iOS asks once for each new server. **Always Allow**, or Rex can't wake it. The question shows the secrets of all servers, so no picture of it goes anywhere.
- If iOS doesn't ask, the iPhone still has the old list. In our test, the first tap after a change used the old list and a tap five minutes later the new one.

## Nightly copies

Asks once whether AWS may copy the disk every night, for about $2 to $5 a month. It saves work that was never pushed. For a client's server, ask the pilot whether the client agrees, because a copy holds everything on it, also its keys. The answer is in `private/NAME.json`, as `nightly_copies`.

- **"AWS makes the first copy of the disk tonight":** normal on the first day.
- **"AWS should copy the disk every night, but didn't":** there is no copy from the last 2 days. `aws dlm get-lifecycle-policy` shows the state of the schedule. The rest of the setup is done.

## Final check

Tests the firewall, the accounts, the network and each project. Every `FAIL` names one thing, and the line below it says why. `uv run infra/server.py check private/NAME.json` repeats only this part.
