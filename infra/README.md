# Setup guide

These scripts create one client's server, connect it to a private network, install the software and test the result. They run on a Mac.

- [Before you start](#before-you-start)
- [Once per client](#once-per-client)
- [Create a server](#create-a-server)
- [Daily use](#daily-use)
- [Change something](#change-something)
- [Remove a server](#remove-a-server)
- [Config files](#config-files)
- [What each file does](#what-each-file-does)
- [How it protects you](#how-it-protects-you)
- [When something goes wrong](#when-something-goes-wrong)

Run every command from the root of the repository.

## Before you start

You need:

- [uv](https://docs.astral.sh/uv/), the [AWS CLI](https://docs.aws.amazon.com/cli/latest/userguide/getting-started-install.html) version 2 and [Tailscale](https://tailscale.com/download) on the Mac
- an AWS account on the paid plan, because the free plan doesn't include this type of server
- a tailnet with **MagicDNS** and **HTTPS certificates** turned on, and your Mac and phone in it. The client owns the tailnet and invites you

**Cost** in Stockholm on 23 December 2026, before VAT: about $20 a month for 8 hours on 22 days, and about $61 if the server never stops. A paused server costs only its disk, about $6.70 a month.

If your AWS project has a spend limit, keep it above what the server can cost in a month. Shortly before the limit is reached, AWS refuses to start servers, so a paused one stays off.

## Once per client

### 1. AWS roles

Two limited roles do the daily work, so your full sign-in stays out of it. Replace `MY_PROFILE` with the name of your own AWS profile.

```bash
aws login --profile MY_PROFILE --region eu-north-1
aws cloudformation deploy --profile MY_PROFILE --stack-name access-sleipnr \
  --template-file infra/aws/access.yaml --capabilities CAPABILITY_NAMED_IAM --tags sleipnr=access
ACCOUNT=$(aws sts get-caller-identity --profile MY_PROFILE --query Account --output text)
aws configure set role_arn "arn:aws:iam::${ACCOUNT}:role/sleipnr-deploy" --profile sleipnr-deploy
aws configure set source_profile MY_PROFILE --profile sleipnr-deploy
aws configure set region eu-north-1 --profile sleipnr-deploy
```

### 2. A Tailscale key

In the Tailscale admin console, under **Settings > Trust credentials**, create an **OAuth** credential with **Write** for **Policy File** and **Feature Settings**. Then store it in the macOS Keychain. The command asks for the secret and doesn't show it:

```bash
security add-generic-password -U -s sleipnr-tailscale -a CLIENT_ID -T "" -w
```

`-T ""` makes macOS ask each time the key is used. Choose **Allow**, never **Always Allow**, or any program on the Mac could use the key.

### 3. Network rules

Copy [`tailnet.example.json`](tailnet.example.json) to `private/tailnet.json` and fill it in. Leave the project addresses empty for now.

```bash
uv run infra/tailnet.py plan  private/tailnet.json
uv run infra/tailnet.py apply private/tailnet.json
```

> **This replaces all access rules of the tailnet.** Anything the script doesn't list is blocked afterwards, including connections between your own devices. Read the plan first. From then on, new devices wait for your approval.

## Create a server

Copy [`server.example.json`](server.example.json) to `private/dev1.json`. Look up the current Ubuntu image and put its ID in `image`:

```bash
aws ssm get-parameter --profile sleipnr-deploy --region eu-north-1 --query Parameter.Value --output text \
  --name /aws/service/canonical/ubuntu/server/24.04/stable/current/arm64/hvm/ebs-gp3/ami-id
```

Then run these in order. **AWS charges start with `apply`.**

```bash
uv run infra/server.py plan    private/dev1.json     # shows what AWS would create
uv run infra/server.py apply   private/dev1.json     # creates it
uv run infra/server.py join    private/dev1.json     # opens the server's Tailscale sign-in page
uv run infra/server.py setup   private/dev1.json     # installs the newest software, makes the accounts, starts Rex
uv run infra/server.py connect private/dev1.json     # opens the sign-in page of each project's Rex
# Put the addresses that connect prints in private/tailnet.json. Then:
uv run infra/tailnet.py plan   private/tailnet.json  # shows the new rule for each project
uv run infra/tailnet.py apply  private/tailnet.json  # lets your Mac and phone reach the projects
uv run infra/server.py check   private/dev1.json     # tests that everything is complete and closed
```

During `join`, sign in on the page that opens. Then approve the server on the [Machines page](https://login.tailscale.com/admin/machines), but only if it shows `tag:server`. Do this and `setup` soon after `apply`: a server doesn't switch itself off before `setup` has run.

During `connect`, sign in and approve again, once per project. A project's device is called `dev1-p1` and must show **you** as its owner and **no tag**, because Rex lets in only its owner. Rex then requests an HTTPS certificate, which took about half a minute in our test.

The first `setup`, `connect` or `check` of the day asks you to confirm your Tailscale sign-in in the browser. That confirmation lasts 12 hours.

### Connect the Rex apps

1. **Turn Remote Control off in each app first**, under **Settings > General > Client Info** on the Mac. Otherwise an agent on the server could use the app, for example to open a web address or paste your clipboard. `check` tests this for every app that is connected at that moment.
2. On the Mac, choose **Add Remote Host…** and enter `https://dev1-p1.YOUR-TAILNET.ts.net`.

### Log the agent in

Do this once per project, in a normal terminal and not in a Rex one: Rex saves what its terminals show, and the token appears on the screen. Connect with `ssh p1@dev1` and run `claude setup-token`. Open the link it prints, sign in, and copy the token. This command then asks for it, without showing it:

```bash
read -rsp 'Token: ' T && (umask 077; printf 'export CLAUDE_CODE_OAUTH_TOKEN=%s\n' "$T" > ~/.config/sleipnr/claude.env); unset T; clear
```

Close the terminal window afterwards. The token lasts a year.

### Wake the server when Rex opens

`server.py start` needs your AWS sign-in. This doesn't, so it also works from the iPhone. Opening Rex calls a small function in AWS that can start this one server and do nothing else. The server is ready after about 20 seconds, and Rex reconnects by itself.

1. Set `wake_profile` in `private/dev1.json` to your full AWS profile. Creating the function needs it, because the function gets a small role of its own.
2. Create the function:

   ```bash
   aws login --profile MY_PROFILE
   uv run infra/wake.py plan  private/dev1.json
   uv run infra/wake.py apply private/dev1.json
   ```

3. **On the Mac:** run `uv run infra/wake.py watch private/dev1.json`. From then on, the server wakes each time Rex comes to the front. This stays on after a restart of the Mac. `unwatch` turns it off.
4. **On the iPhone:** run `uv run infra/wake.py phone private/dev1.json` on the Mac. It copies the address and then the secret, so you can paste them on the iPhone.
   - In the Shortcuts app, create a shortcut called **Wake dev1** with the action **Get Contents of URL**. Paste the address, set the method to **POST** and the request body to **JSON**. Add a text field with the key `secret`, and paste the secret as its value.
   - Create an automation with the trigger **App**. Choose Rex and **Is Opened**, let it run without asking first, and pick **Wake dev1**. Without this, the shortcut only runs when you tap it.
   - Never share the shortcut, because the secret is in it.

Opening Rex just to read an old conversation also wakes the server. If you don't use it, it goes back to sleep after 15 minutes.

If you lose the iPhone, run `wake.py renew`. The old secret stops working at once, and the Mac uses the new one by itself. Then set up the iPhone again.

## Daily use

| Command | What it does | Changes something? |
|---|---|---|
| `server.py plan` | Shows what AWS would change | No. It makes a draft in AWS and deletes it again |
| `server.py apply` | Creates or updates the server | Yes, and AWS charges for it |
| `server.py join` | Connects a new server to the tailnet | Yes, once |
| `server.py setup` | Installs or upgrades the software, adds missing project accounts and starts Rex for each | Yes |
| `server.py connect` | Connects each project's Rex to the tailnet and prints its address. Skips projects that are already online | Yes, once per project |
| `server.py check` | Tests the firewall, the network, the accounts, the software and the connection to each project, and shows available updates | No |
| `server.py start` | Starts a paused server | Yes, and AWS charges for it |
| `server.py stop` | Pauses the server and closes everything that runs on it | Yes |
| `wake.py plan` | Shows what AWS would change for waking the server | No. It makes a draft in AWS and deletes it again |
| `wake.py apply` | Creates or updates the wake function in AWS | Yes |
| `wake.py renew` | The same with a new secret. The old one stops working | Yes |
| `wake.py watch` | From now on, wakes the server when Rex opens on this Mac | Yes, on the Mac |
| `wake.py unwatch` | Stops doing that | Yes, on the Mac |
| `wake.py phone` | Copies the address and the secret for the iPhone, then empties the clipboard | No |
| `wake.py now` | Wakes the server | Yes, and AWS charges for the server |
| `tailnet.py show` | Prints the network rules, without using the key | No |
| `tailnet.py plan` | Compares the rules with Tailscale | No |
| `tailnet.py apply` | Makes Tailscale match the rules | Yes |

Each command takes the config file as its second argument, and can be run again at any time.

**The server pauses itself** after 60 minutes without work. Work means that a terminal had input or output, or that the projects used more than 10% of one processor core. If nobody uses it after a start, for example because you only read an old conversation, it pauses after 15 minutes. Files stay, but running programs are closed. Starting it again took 17 to 24 seconds in our tests, and the projects were back on the tailnet without a new sign-in. Rex then reopens its tabs, and Claude Code comes back in the same conversation. Other programs, such as a dev server, have to be started again. To keep the server on while something runs quietly, connect as `ubuntu` and run `sudo touch /etc/sleipnr/keep-on`. Delete that file afterwards. `check` fails while it exists.

## Change something

- **Add a project:** add `p2` to `projects` in both config files and run `server.py setup` and `connect`. Put the address in `private/tailnet.json`, then run `tailnet.py apply` and `server.py check`. Use these neutral names, because device names can end up in public certificate logs.
- **Upgrade Rex and Claude Code:** run `setup`. It always installs the newest release of both. Claude Code comes from the `latest` channel, because `stable` is about a week behind and can lack the newest models. A Rex that is already running keeps its version until the server pauses or restarts, because restarting Rex closes its programs. No version is written in the code, because Rex offers only its newest one. `check` shows what is installed and whether an update is available.
- **Get a larger or smaller server:** change `instance_type`, then run `plan` and `apply`. AWS restarts the server.
- **Change the first-boot script** in [`server.yaml`](aws/server.yaml): it runs once, so only new servers get the change. Applying it to an existing server still restarts that server.
- **Change when the server pauses:** change `install_idle_check` in [`setup.sh`](scripts/setup.sh) and run `setup`. The server keeps running.
- **Never change `image` or `disk_gib` of an existing server.** AWS would replace the server and wipe its disk. `plan` warns about this, and the stack policy makes AWS refuse it.

## Remove a server

> **This deletes the server, its disk and all work on it.** Push your work first. There is no undo.

There's no script command for this on purpose. Look at what the stack contains, then delete it:

```bash
export AWS_PROFILE=sleipnr-deploy AWS_REGION=eu-north-1
aws cloudformation describe-stack-resources --stack-name sleipnr-dev1 \
  --query 'StackResources[].[LogicalResourceId,PhysicalResourceId]' --output table
```

```bash
aws cloudformation delete-stack --stack-name sleipnr-dev1
aws cloudformation wait stack-delete-complete --stack-name sleipnr-dev1
```

Then remove the server and its projects from the Tailscale Machines page, and revoke each project's agent token.

## Config files

Both hold real values, so they stay in `private/`. That folder isn't in git: keep a backup of your own.

**`private/dev1.json`**, one per server:

| Field | Meaning |
|---|---|
| `name` | Name of the server on the tailnet. The AWS stack is called `sleipnr-` plus this name |
| `profile` | AWS profile to use, normally the limited `sleipnr-deploy` |
| `region` | AWS region, such as `eu-north-1` |
| `image` | ID of the Ubuntu 24.04 ARM image. Set it once and never change it |
| `instance_type` | A `t4g` type. The roles allow `t4g.small` to `t4g.xlarge` |
| `disk_gib` | Size of the disk, at least 20. Set it once and never change it |
| `projects` | Project accounts on the server: `p1`, `p2` and so on |
| `wake_profile` | Only for `wake.py`: your full AWS profile, such as `MY_PROFILE` |

**`private/tailnet.json`**, one per tailnet:

| Field | Meaning |
|---|---|
| `keychain` | Name of the Tailscale key in the macOS Keychain |
| `login` | Your Tailscale login |
| `mac`, `phone` | Their Tailscale addresses, which start with `100.` |
| `projects` | Address of each project's Rex device. Leave it empty until `server.py connect` prints it |

## What each file does

The commands are in this folder. `lib/` holds what they share, `aws/` what AWS gets, and `scripts/` what runs on the server.

| File | Runs on | Purpose |
|---|---|---|
| [`server.py`](server.py) | Mac | The commands for a server |
| [`tailnet.py`](tailnet.py) | Mac | The network rules, and the commands to compare and apply them |
| [`wake.py`](wake.py) | Mac | The commands for waking the server when Rex opens |
| [`lib/server_config.py`](lib/server_config.py) | Mac | What a server's config file may contain |
| [`lib/aws.py`](lib/aws.py) | Mac | Calls AWS, and plans and deploys templates |
| [`lib/devices.py`](lib/devices.py) | Mac | Finds the servers and projects on the tailnet, and refuses devices that aren't yours |
| [`lib/remote.py`](lib/remote.py) | Mac | Runs a script on a server through Tailscale SSH |
| [`lib/keychain.py`](lib/keychain.py) | Mac | Reads and saves secrets in the macOS Keychain |
| [`lib/watcher.py`](lib/watcher.py) | Mac | Installs and removes the background program that waits for Rex |
| [`lib/rex_opened.js`](lib/rex_opened.js) | Mac | That background program. It notices that Rex opened and runs `wake.py now` |
| [`lib/common.py`](lib/common.py) | Mac | Reading configs, waiting and reporting errors, shared by all |
| [`aws/server.yaml`](aws/server.yaml) | AWS | The network, firewall, server and disk, and the first-boot script |
| [`aws/wake.yaml`](aws/wake.yaml), [`aws/wake_function.py`](aws/wake_function.py) | AWS | The function that wakes the server, and its address |
| [`aws/access.yaml`](aws/access.yaml) | AWS | The two limited roles |
| [`aws/stack-policy.json`](aws/stack-policy.json) | AWS | Stops an update from replacing or deleting the server |
| [`scripts/setup.sh`](scripts/setup.sh) | Server | Installs the software and prepares the accounts. `server.py setup` sends it there |
| [`scripts/idle.sh`](scripts/idle.sh) | Server | Pauses the server when nobody works. `setup` installs it |
| [`scripts/check.sh`](scripts/check.sh) | Server | The tests. `server.py check` sends it there |

## How it protects you

- **No open door.** The firewall has no inbound rule, and ordinary SSH is off. The only way in is Tailscale.
- **Limited AWS access.** `sleipnr-deploy` can only manage Sleipnr servers. `sleipnr-build`, which CloudFormation uses, can't open the firewall or give a server AWS credentials.
- **Waking can only start.** The wake function may start one server, and nothing else in AWS. Its address is public, so it refuses everyone who doesn't know the secret. AWS only has the secret's hash. The secret is in the Mac's Keychain and in your iPhone's shortcut. Someone who steals it can cost you server hours, but can't get into the server. AWS keeps a log of the starts for 30 days.
- **Rules with tests.** The network rules carry their own tests. Tailscale runs them before it accepts a change, and refuses the change if one fails.
- **No overwriting.** `tailnet.py apply` stops if someone changed the rules after it read them.
- **Known sources.** Rex and Claude Code come from their makers' signed package sources. `setup` stops if a signing key isn't the one written in the script.
- **Known server.** SSH only accepts the host keys that Tailscale reports for the server.
- **Sign-in links stay private.** They open in the browser and are never printed.
- **Your devices stay yours.** `check` fails if a project can control a connected Rex app.
- **Tests that can't run count as failed.** The one exception is a Rex app that isn't connected: `check` can't test it, and says so if Rex still lists it.

## When something goes wrong

| Message or problem | What to do |
|---|---|
| AWS says the session has expired | Run `aws login --profile MY_PROFILE` |
| `The Keychain gave no key` | You chose **Deny**, or the name in `keychain` is wrong. See [A Tailscale key](#2-a-tailscale-key) |
| `The rules changed since they were read` | Someone else edited them. Run `plan` again and read it before `apply` |
| `is paused or offline. Run start first.` | Run `start`. If AWS refuses, check the spend limit |
| `The tailnet has a dev1 that is offline` | An old server with this name is still listed. If you removed that server, delete its device on the Machines page |
| `dev1-p1 is not on the tailnet. Run connect.` | Run `connect`. This happens if the server paused before the sign-in was finished, because waiting for a sign-in doesn't count as work |
| `this Mac must reach port 443 of dev1-p1` | Its address in `private/tailnet.json` is missing or old, or the rules weren't applied |
| No sign-in link appears during `join` | The first-boot script failed. Read it with `aws ec2 get-console-output`. There is no other way in, so fix [`server.yaml`](aws/server.yaml), remove the server and create it again |
| `The signing key of ... changed` | Don't work around it. Check on the maker's site whether they announced a new key |
| Opening Rex on the Mac doesn't wake the server | Run `wake.py now` and read its answer. Errors from the background are in `~/Library/Logs/sleipnr-wake.log`. After moving this folder, run `watch` again |
| `The security token included in the request is invalid` in the stack's events | Your sign-in is too old. Simple commands still work with it, but CloudFormation can't use it. Run `aws login --profile MY_PROFILE` |
| `wake.py apply` failed the first time and now always fails | AWS keeps an empty stack called `wake-dev1` in the state `ROLLBACK_COMPLETE`. Check that it has no resources, delete it, and run `apply` again |
| Waking says `Refused.` | The secret is old or was pasted wrongly. Run `wake.py phone` and paste it again |
| The server never pauses | Connect as `ubuntu` and run `journalctl -u sleipnr-idle`. Look for a `keep-on` file or an open terminal |
