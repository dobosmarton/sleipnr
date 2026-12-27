# The wizard's steps

One heading per step, in the wizard's order and with the name it shows. Read only the steps that aren't done yet.

What the pilot needs before the first step: a Mac and an iPhone, an AWS account that may be charged, a Tailscale account, and a Claude subscription, because Claude Code is the agent that runs on the server. For a client's server, the client owns the AWS account and the tailnet, and invites the pilot.

## Tools on this Mac

Installs what is missing with Homebrew, after a yes.

## Your answers

Name, number of projects, size, region. The answers go into `private/NAME.json`. The number of projects and the size can change later. The disk and the name can't.

## AWS sign-in

A page opens to sign in. A new account needs the **paid plan**, because the free plan has no such servers, and a spend limit above the server's price. AWS stops starting servers about a week before the limit would be reached, with a plain "Access Denied".

## AWS roles

Nothing to do. "The security token included in the request is invalid" means that the sign-in is too old for CloudFormation, although it works for everything else. The wizard signs in again and repeats this once.

## Your devices

The pilot turns Tailscale on, on the Mac and the iPhone, with the same account. If the Mac's Tailscale keeps going off, look for another VPN, which can switch it off.

## Tailscale key

The pilot creates an **access token** on Tailscale's Keys page, set to 1 day, and pastes it into the wizard. Only an owner, admin, IT admin or network admin can create one, and making the wizard's key takes an owner or admin.

The access token can do everything the pilot can. The wizard uses it once, to make its own limited key, and then deletes it at Tailscale. If it says that it couldn't, the pilot deletes the token on the same page right away.

macOS then asks before each use of the limited key: **Allow**, never **Always Allow**, or any program on the Mac could use it. "May not do this: …" names rights that are missing. Running `setup` makes a new key; the pilot deletes the old one under Trust credentials.

## Network rules

**Replaces all access rules of the tailnet**, after a yes. What the new rules don't list is blocked, also between the pilot's own devices. In a tailnet that is used for other things, go through the shown changes together before the yes.

## The server

**AWS charges from here on.** The wizard shows the price and what AWS will create, and asks. "The code has changed since" is not an error: `uv run infra/server.py plan` shows the difference. Applying it to an existing server can restart or replace it, so read the plan together first.

## Awake

Only `setup` shows this step. It starts a paused server, after a yes.

## Joining your network

A page opens where the pilot signs the server in. The wizard approves only the device with the expected name and `tag:server` that appeared after that.

- **"… asks to join, but … was expected":** an unknown device is waiting. Look at it on the [Machines page](https://login.tailscale.com/admin/machines) together. Approve it only if the pilot knows what it is.
- **"… that is offline":** an old server with this name is still listed. If it was removed, the pilot deletes its device there.
- **No page opens:** the first-boot script failed. `aws ec2 get-console-output` shows why. The output can hold a sign-in link, so quote only the error.

## Software

Takes a few minutes. Tailscale asks the pilot once per 12 hours to confirm the sign-in in the browser. "The signing key of … changed" is a reason to stop: check on the maker's site whether they announced a new key.

On a server that already runs, the projects keep their old settings until the next pause and start. If Final check then fails on a test about a project's programs, sites or network, run `server.py stop` and `server.py start`, after a yes: this closes everything that runs.

## Projects

One page per project. Each project's device belongs to the pilot and has **no tag**, unlike the server.

## Claude

Per project: open the link, approve, copy the token from the window and paste it where it asks. A wide window keeps the token on one line. The token appears on the screen, so this needs the Terminal app: Rex and coding agents save what they show. The token lasts a year. The wizard sees only that a token was saved, not whether it still works.

## Rex on this Mac

The wizard first tries a harmless action on the app. If the app accepts it, the pilot turns **Remote Control** off, or an agent on the server could use the app. Then the pilot adds each project that is missing: **Add Remote Host**, and paste the address that the wizard copied. Rex has no command for this, because `rex hosts add` never reaches the app. The step is done once the app is connected, so in `status` it is open while Rex is closed.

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

## Final check

Tests the firewall, the accounts, the network and each project. Every `FAIL` names one thing. `uv run infra/server.py check private/NAME.json` repeats only this part.
