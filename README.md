<div align="center">
  <h1>Dead Man's Switch</h1>
  <p>
    <img src="https://static.wikia.nocookie.net/lostpedia/images/9/9d/Execute.jpg/revision/latest?cb=20060225233133" alt="Execute Button" width="300" />
    <img src="https://static.wikia.nocookie.net/lostpedia/images/f/fa/Counter_108.jpg/revision/latest?cb=20080105154947" alt="Counter 108" width="300" />
  </p>
</div>

<p align="center">
  <em>“Just like Desmond in the hatch — check in every once in a while... or the switch will be triggered.”</em>
</p>


> **A free, private, and efficient dead man's switch emailer on GitHub**

*Ensuring your important messages reach the right people when it matters most.*

## 🎯 What is this?

A **dead man's switch** that monitors your GitHub activity and automatically sends emails to your chosen recipients if you go silent for too long. This is a digital safety net that ensures important communications reach your loved ones and handles critical matters when you cannot.

### 🔥 **Why This is the Best Dead Man's Switch Available:**

- **🆓 100% FREE** - Thanks to GitHub Actions free tier (compared to paid services that cost monthly)
- **🔧 NO DEPENDENCIES** - Pure Python stdlib; just use this as a template and configure the variables
- **🔒 ULTRA PRIVATE** - Keep configuration in a private repository; messages go to your SMTP provider and recipients
- **⚡ EFFICIENT** - Takes seconds to run, won't impact your GitHub Actions quota
- **🎨 FULLY CUSTOMIZABLE** - Write any emails you want, to anyone you want
- **📧 BROAD EMAIL SUPPORT** - Works with 11 major providers (Gmail, Outlook, iCloud, Yahoo, ProtonMail, Fastmail, Zoho, AOL, GMX, Mail.com, Yandex) across 18 domain aliases
- **📅 FLEXIBLE SCHEDULE** - Decide on how often to check for activity
- **⚠️ ESCALATION SYSTEM** - Configurable countdown of warning commits before the final trigger (note: warnings are silent — no warning *emails*, just commits to the repo)
- **🧪 TESTABLE** - Built-in test mode so you don't accidentally trigger it
- **🤖 MANUAL TESTING** - Test anytime with the GitHub Actions GUI; manual runs never advance state

## 🚀 Quick Start

### 1. Create Your Private Copy (Recommended)

```bash
# Click the "Use this template" button (green button next to "Fork")
# Select "Create a new repository" 
# Make sure to check "Private repository" for maximum confidentiality
# This ensures your configuration and messages remain completely private
# 
# Alternatively, you can fork the repository (which will be public)
# and use only repository secrets and variables in your emails
# You will still get confidential emails, but your configuration will be visible
```

> **Who can operate the switch.** Use a personal repository and restrict write access to people and workflows you trust with its code and recipients. Armed runs verify the GitHub account that pushed to the default branch and use GitHub’s push timestamp. A collaborator or bot using its own account cannot supply an owner heartbeat, even if its commit has your name and email. Automation using your personal credential acts as you. Keep that credential off automated jobs. The Actions token must be allowed to make ordinary fast-forward state pushes. If branch rules reject them, the run stops.

### 2. Customize Your Emails

We've provided some template examples in the `emails/` folder to get you started:

- `gf.txt.template` - For your significant other
- `will.txt.template` - For legal/official matters  
- `loan_shark.txt.template` - For special circumstances

**Important:** Any `.txt` file you place in the `emails/` folder will be sent as an email if the switch is triggered. Create as many as you need for different recipients and purposes. Templates will not be sent.

### 3. Set Up Repository Secrets

Go to your repository → Settings → Secrets and variables → Actions → New repository secret

**Required Secrets:**
- `MY_EMAIL` - Your email address (Gmail, Outlook/Hotmail, iCloud, Yahoo, ProtonMail, Fastmail, Zoho, AOL, GMX, Mail.com, Yandex supported — see the full table in the [Email Setup Guide](#-email-setup-guide))
- `MY_PASSWORD` - Your email app password (see [email setup guide](#-email-setup-guide))

- `DMS_DELIVERY_KEY` — optional. By default, receipt IDs depend on the repository, template name, and committed template bytes. Changing a recipient or other runtime value during a partial delivery requires operator reconciliation. To detect such changes automatically, generate an independent random secret once (for example with `openssl rand -hex 32`) and store it as an Actions secret. The switch then authenticates the rendered message and sender as part of the receipt. Back it up securely and keep the same value throughout any partial delivery.
- `DMS_TEMPLATE_VALUES` — for custom email placeholders, create a secret containing a JSON object of names and string values, for example `{"EMERGENCY_SUBJECT":"House instructions","IMPORTANT_CONTACT":"contact@example.org"}`. JSON strings can contain escaped newlines. The five placeholder names in the shipped examples also have explicit workflow mappings for existing setups. A missing referenced value fails template validation. Other repository and runner secrets are unavailable to templates.

**Upgrading an existing copy.** Move custom placeholders into `DMS_TEMPLATE_VALUES`, and push a fresh heartbeat to the default branch from your personal account. Keep any existing warning, delivery and terminal commits. Check the first scheduled Actions run for missing activity or permissions. Manual runs send only to your test mailbox.

### 4. Set Up Repository Variables

Go to Settings → Secrets and variables → Actions → Variables tab → New repository variable

**Required Variables:**
- `HEARTBEAT_INTERVAL` - Hours between required commits (minimum: 24)
- `NUMBER_OF_WARNINGS` - Silent warning commits before final trigger (recommended: 2). Each warning extends the deadline by one `HEARTBEAT_INTERVAL`. No email is sent on a warning — see [How It Works](#-how-it-works).
- `ARMED` - Set to `true` for live mode, `false` for testing

**Note:** These variables can also be edited directly in `.github/workflows/dms.yaml`. Repo variables override the workflow defaults; workflow_dispatch GUI inputs override both.

**Example Configuration:**
```
HEARTBEAT_INTERVAL = 336    # 2 weeks (recommended)
NUMBER_OF_WARNINGS = 2      # 2 silent warning commits (recommended)
ARMED = false               # Test mode (change to true when ready)
```

With the recommended settings (2 weeks + 2 warnings), your final emails will be sent approximately 6 weeks after your last authenticated push. The rough formula is `HEARTBEAT_INTERVAL * (NUMBER_OF_WARNINGS + 1)`, plus up to one cron interval (24 h on the default schedule) per escalation — so the recommended config fires somewhere between 42 and 45 days after the owner's last commit.

### 5. Commit and Push (only if you customized templates locally)

If you cloned the repo locally and edited the `emails/*.txt` files there, push them now:

```bash
git add .
git commit -m "Set up my dead man's switch"
git push
```

If you did everything through the GitHub UI (created from template, edited the email files in the web editor, set secrets/variables in Settings), there's nothing local to commit — skip straight to **5b**.

### 5b. Verify everything works before relying on it

Before you trust the switch with anything important, trigger one manual run so you'll get the test emails delivered to yourself:

1. Go to the **Actions** tab → "Dead Man's Switch" workflow → **Run workflow**
2. **Leave `armed` set to `false`** for the verify run. That puts the switch in `DISARMED` mode, which sends one self-test email per `.txt` file *to your own MY_EMAIL*. This is the only state that reliably exercises the full send path.
3. Confirm you receive one test email per `.txt` file in your `emails/` directory.

> **About `armed=true` manual dispatch:** it's safe (manual dispatch never advances state), but its behavior depends on what state your repo is in. If you just pushed a heartbeat, the state is `ALIVE` and the run prints `"No action needed"` with no email sent — *not* a sign of failure, just a no-op. If you've let enough time pass to reach `ISSUE_WARNING` or `PASSED_AWAY`, the run parses templates and exercises SMTP (redirected to your own address). Most users should stick with `armed=false` for the verify step.

If any `${VAR}` placeholder is unset, any template is malformed, or `MY_EMAIL`/`MY_PASSWORD` is missing, the run fails loudly with an actionable error. The same checks run at every warning step under armed mode — so a setup error surfaces at warning #1, not at PASSED_AWAY weeks later when nobody is around to fix it.

**🎉 Done!** Your dead man's switch is now active!

### 6. Sending Heartbeat Commits

Push to the default branch from your own GitHub account at least once per heartbeat interval. The server records when your account pushed, so the commit’s local author name, email and date do not identify you. For example:

```bash
# Example 1.
git commit --allow-empty -m "Heartbeat"
git push
```

```bash
# Example 2.
git commit --allow-empty -m "4 8 15 16 23 42"
git push
```

## View switch status locally

From a current checkout of your default branch, sign in to the GitHub CLI with read access to the repository, its Actions variables and its workflow. From the repository root, start the dashboard with Python 3.13 or later.

```bash
python -m frontend.app
```

Open <http://127.0.0.1:8000/>. The page shows the repository’s armed setting, the timestamp of its last verified owner heartbeat, scheduled workflow status, and the next action under the current evidence. **Refresh status** reads a new snapshot. The dashboard binds to loopback and uses the switch’s read-only status checks. It requires no mail credentials. Use `--port 8001` to choose another local port and Ctrl+C to stop the server.

## 📧 Email Template Format

Create `.txt` files in the `emails/` folder. The parser is strict:
- Lines before the first blank line are headers (`key: value` format)
- `To:` and `Subject:` are both required, and may not appear twice
- Everything after the first blank line is the body
- `${VAR}` placeholders anywhere in the file are substituted from the explicit template values; **missing vars fail the run**
- A bare `$` (e.g. `"You owe me $5"`, `"$HOME"`, regex `$` anchors) is left as literal text — only the `${IDENT}` form triggers substitution
- Placeholder names must match `[A-Za-z_][A-Za-z0-9_]*` (the same constraint GitHub already enforces on repo variable/secret names). `${dash-name}` or `${space inside}` is silently left as literal text — by design.
- UTF-8 with or without BOM is fine; CRLF line endings are normalized
- **Only `To:` and `Subject:` are recognised.** `Cc:`, `Bcc:`, `Reply-To:`, and any other header lines are silently dropped. If you want to send the same body to multiple recipients, create one `.txt` file per recipient (the switch sends them as separate emails).

Here are examples from the provided templates:

### Personal Message Example (from gf.txt.template)
```
To: gf@gmail.com
Subject: Oops, I did it again

Hey Babe,

OK, don't freak out. You're reading this probably because I'm dead or I forgot to turn off my dead man's switch again.

Hopefully it's the latter, so just text me saying that I'm a dumbass and that I forgot to turn off my dead man's switch.
If it's the former though, I'm sorry that I'm literally ghosting you. I hope it wasn't one of those accidents like in Final Destination.

My laptop password is ${LAPTOP_PASSWORD}. You know what to do.

Here is also something I want no one but you to know:
${SECRET_MESSAGE_TO_GF}

Please look after our dog, he's a good boy. Also wear pink to my funeral.
See you in another life.

P.S. I love you.
```

### Special Circumstances Example (from loan_shark.txt.template)
```
To: ${LOAN_SHARK_EMAIL}
Subject: I'm a dead man

Hey,

You said I'll be a dead man if I don't pay you back. Well, I hate to break the news but I'm actually a dead man.

You can collect the 5 grand I owe you from my bff ${PERSON_I_HATE_THE_MOST}, he'll be good for it.

Keep the change.
```

### Legal/Official Example (from will.txt.template)
```
To: saul.goodman@shady-law.com
Subject: I'm dead

Hey, I'm dead. I have 200 bucks in my bank account.
I want you to give that and also all my stuff to my girlfriend. You can reach her at ${GF_EMAIL}.

Thank you for your service,
Like you always said: "It's all good, man."
```

### Required Template Variables (for the shipped examples)

If you copy any of the shipped `.txt.template` files to `.txt` and run with `ARMED=true`, the strict-substitution parser will fail at runtime if any of these are unset. Add them as **repo variables** (non-sensitive — like email addresses) or **repo secrets** (sensitive — like passwords). Or just delete the lines that reference them.

| Template               | Vars referenced                                   | Treat as |
| ---------------------- | ------------------------------------------------- | -------- |
| `gf.txt.template`      | `LAPTOP_PASSWORD`, `SECRET_MESSAGE_TO_GF`         | Secret   |
| `will.txt.template`    | `GF_EMAIL`                                        | Variable |
| `loan_shark.txt.template` | `LOAN_SHARK_EMAIL`, `PERSON_I_HATE_THE_MOST`   | Variable |

### Environment Variable Examples

Add the custom names to the DMS_TEMPLATE_VALUES secret before using them:

```
To: ${GF_EMAIL}
Subject: ${EMERGENCY_SUBJECT}

Important information is stored in ${SECRET_LOCATION}.
Contact ${IMPORTANT_CONTACT} for assistance.

The password for my accounts is ${BACKUP_PASSWORD}.
```

## ⚙️ Configuration Options

### Heartbeat Interval
- **Minimum:** 24 hours (due to cron job in GitHub Actions)
- **Recommended:** 336 hours (2 weeks)
- **Maximum:** Whatever timeframe works for your situation

### Warning System
- **0 warnings:** Immediate final emails when deadline missed (if you think people are after you)
- **2 warnings:** Recommended for most users (~6 weeks total with 2-week heartbeat — see the timing note next to step 4)
- **4+ warnings:** If you're really forgetful

### Delivery, interruptions and recovery

At the final deadline the switch establishes a verified SMTP connection and pushes a delivery claim. It sends one message per committed template and records each SMTP acceptance before proceeding to the next. The terminal `passed away` commit is written after all acceptances. The Git commits contain opaque receipt identifiers. They omit recipient addresses and template text. An acceptance means the SMTP server accepted a message for delivery; a subsequent bounce remains possible.

If delivery stops, inspect the failed Actions run and the latest checkpoint. The next eligible run waits out a 30-minute claim, skips recorded acceptances and retries the remaining messages with the same Message-ID. A server may accept a message immediately before the runner loses the response or fails to save its receipt. SMTP offers no atomic operation across those systems, so that one message may be delivered twice. A changed committed template or template list holds further sends until you reconcile the settings. With DMS_DELIVERY_KEY, changes to the sender or rendered values also hold the batch. With default receipts, keep recipient mappings and other template values fixed during partial delivery. Restoring the original values and delivery key allows the existing batch to resume.

A new authenticated owner push restarts the warning ladder, including after a partial delivery. Existing receipts still suppress repeats. A terminal marker remains terminal, including after an owner push. If you genuinely need a new deployment, disable the old workflow and start a fresh private template copy with a new key and reviewed recipients. Leave the existing history intact for reconciliation.

During an armed run, templates are read from the exact committed tree, and empty state commits are built from its immutable Git tree. Local untracked, staged and unstaged files are excluded. Local armed runs need a fresh checkout, authenticated Git and GitHub CLI access, exported `GITHUB_REPOSITORY=owner/repository`, and a default-branch checkout. Use `--manual-dispatch` for local tests that should send only to yourself.

### Armed vs Test Mode
- **Test Mode (`ARMED=false`):** Sends emails to you only for testing
- **Armed Mode (`ARMED=true`):** Sends emails to recipients if you are inactive for the amount of time you specify in `HEARTBEAT_INTERVAL` in combination with `NUMBER_OF_WARNINGS`.

### Optional: public-GitHub-activity fallback (v2.1+)

Opt-in, off by default. If your commits-to-this-repo cadence is
patchy but you're active on **other** GitHub repos, you can have
the switch consult your public activity feed before advancing
state. See [GitHub activity as fallback liveness signal](#-optional-github-activity-as-fallback-liveness-signal) for setup, limitations, and threat model.

## 🔍 Optional: GitHub activity as fallback liveness signal

An armed scheduled run checks authenticated activity on this repository’s default branch. The newest known push must match the checkout, and the switch must be able to verify the monitored owner’s heartbeat and any prior delivery checkpoints. Missing evidence or a stale checkout stops escalation. If you also work in other public repositories, the switch can check your public GitHub activity after the ordinary heartbeat deadline. An eligible event keeps you alive for that run.

### Setup

1. In *Settings → Secrets and variables → Actions → Variables*, set `CHECK_PUBLIC_ACTIVITY` to the literal `true`. `false` or an unset value disables the additional check. For a personally owned repository, the monitored login defaults to its owner. For an organization repository, set `GH_USERNAME` to your personal GitHub login. Update an explicit `GH_USERNAME` if you rename your account.
2. The public feed accepts unauthenticated requests. To use an authenticated request budget, create a fine-grained personal access token with an expiration and public repository access. This endpoint requires no additional account or repository permissions. Store the token as `GH_ACTIVITY_TOKEN` in the repository’s Actions **Secrets** tab. Paste the token without quotes or trailing whitespace. [GitHub’s access-token guide](https://docs.github.com/en/authentication/keeping-your-account-and-data-secure/managing-your-personal-access-tokens) · [Public user events API](https://docs.github.com/en/rest/activity/events#list-public-events-for-a-user)
3. If you filter automation, set `BOT_AUTHOR_PATTERNS` or `BOT_MESSAGE_PATTERNS` as Actions variables, one regular expression per line. The author filter matches the GitHub actor login, for example `^renovate$`. Logins ending in `[bot]` are already excluded. The message filter checks available PR, issue, review, comment and release text, for example `^chore\(deps\):`. Push events supply no commit message for that filter. Check that your patterns preserve your own activity.

### Verify your setup

Open *Actions → Dead Man’s Switch → Run workflow* and select `armed=false`. Before a terminal state has been recorded, this self-test validates the switch configuration and sends the configured test messages to your own mailbox. A malformed activity token, invalid regular expression or unrecognized `CHECK_PUBLIC_ACTIVITY` value appears in the run log. When the monitored login differs from the repository owner, the log prints a notice so you can check its spelling. Manual dispatch skips the public feed, so it cannot verify token expiration or API access.

The first armed scheduled run **after the heartbeat deadline** exercises the feed. A `Public activity override: keeping ALIVE` notice identifies the event type, repository and timestamp that prevented escalation. If the activity check is inconclusive, the run fails before writing a warning or sending final messages. Check the Actions log and the token’s expiry. Replace `GH_ACTIVITY_TOKEN` before it expires and revoke the old token after verifying the replacement. The switch sends no token-expiration reminders. If public activity has repeatedly kept the switch alive, a manual `armed=false` test also checks the SMTP login after an app-password rotation.

### What gets checked

The event must belong to the monitored login and a public repository other than this switch. The switch accepts the following GitHub event types.

- `PushEvent`, `CreateEvent`, `DeleteEvent`, `ReleaseEvent`, `CommitCommentEvent`
- `PullRequestEvent`, `PullRequestReviewEvent`, `PullRequestReviewCommentEvent`, `IssuesEvent`, `IssueCommentEvent`
- `GollumEvent` (wiki edits), `MemberEvent`, `PublicEvent`, `DiscussionEvent`, `DiscussionCommentEvent`

Watching, starring and forking do not count. Private activity and GitHub Enterprise Server activity are outside the GitHub.com public feed. An automated push to a backup mirror under your own login can satisfy this check. Use a separate automation identity or keep the optional feed disabled if the mirror would mask inactivity.

The switch reads up to three pages of 100 events. GitHub retains up to 300 events from the past 30 days and documents delays of 30 seconds to six hours. A recent push elsewhere may therefore be absent when the switch checks. A push to this switch’s default branch remains the direct way to record a heartbeat. The optional lookup sends the configured login and any activity token to GitHub over HTTPS. [GitHub Events API limits and latency](https://docs.github.com/en/rest/activity/events#about-github-events)

Use a heartbeat interval of at most 720 hours when relying on the public feed. If the API fails, relevant events are malformed, or the available events cannot cover the requested window, the switch holds escalation unless it finds an eligible positive event. A complete window with no eligible activity lets the usual warning and delivery schedule proceed.

## 🔧 Email Setup Guide

### Supported Email Providers

This dead man's switch supports **11 major email providers** across 18 domain aliases out of the box:

| Provider            | Domains                       | Notes                                                                                 |
| ------------------- | ----------------------------- | ------------------------------------------------------------------------------------- |
| **Gmail**           | gmail.com                     | Recommended — requires app password                                                   |
| **Outlook/Hotmail** | outlook.com, hotmail.com      | Microsoft's email service (same SMTP host)                                            |
| **iCloud**          | icloud.com, me.com, mac.com   | Apple's email service                                                                 |
| **Yahoo**           | yahoo.com                     | Classic email provider                                                                |
| **ProtonMail**      | protonmail.ch, protonmail.com | ⚠️ Direct SMTP won't work — ProtonMail requires the local Bridge daemon or paid SMTP tokens. Set MY_EMAIL to your ProtonMail address but point MY_PASSWORD at the Bridge token. |
| **Fastmail**        | fastmail.com                  | Requires app-specific password                                                        |
| **Zoho**            | zoho.com, zohomail.com        | Different SMTP for personal (zoho.com) vs. pro (zohomail.com)                         |
| **AOL**             | aol.com                       | Classic email provider                                                                |
| **GMX**             | gmx.com, gmx.net              | German email service                                                                  |
| **Mail.com**        | mail.com                      | Free email with many domains                                                          |
| **Yandex**          | yandex.com, yandex.ru         | Russian email service                                                                 |

All configured providers use STARTTLS on port 587. The client verifies the certificate chain and hostname before it authenticates.

### Gmail Setup (Recommended)
1. Enable 2-Factor Authentication
2. Generate an App Password:
   - Google Account → Security → 2-Step Verification → App passwords
   - Generate password for "Mail"
3. Use your Gmail address for `MY_EMAIL`
4. Use the app password (not your regular password) for `MY_PASSWORD`

### Other Providers
**Supported:** Outlook, iCloud, Yahoo, Hotmail, ProtonMail, Fastmail, Zoho, AOL, GMX, Mail.com, Yandex

Most providers don't require app passwords, but it's recommended for security. Enable 2FA and generate app passwords where available for best practices.

**Special Notes:**
- **ProtonMail:** Requires either ProtonMail Bridge (for personal use) or SMTP tokens (for business accounts)
- **Fastmail:** Requires app-specific passwords for third-party applications
- **Zoho:** Different SMTP servers for personal (@zoho.com) vs. business (custom domain) accounts

## 🎮 How to Test

### GitHub Actions GUI
1. Go to Actions tab in your repository
2. Click "Dead Man's Switch" workflow
3. Click "Run workflow"
4. Enter test parameters (or leave them blank to use the workflow defaults)
5. Click "Run workflow"

> **Manual runs never advance state.** A manual dispatch is automatically tagged as `--manual-dispatch`:
> - It can use a sub-24h heartbeat interval (the validation is bypassed)
> - It will send emails *to you* even if the switch is armed
> - It will **not** write `warning issued` or `passed away` commits, so you can test the armed flow without bricking the real switch.

## 📊 How It Works

```mermaid
graph TD
    A[GitHub Action runs daily] --> D{Switch already triggered?}
    D -->|Yes| E[💤 Do nothing — already declared dead<br/>takes precedence over Armed/Disarmed]
    D -->|No| B{Armed?}
    B -->|No| C[📧 Send test emails to yourself]
    B -->|Yes| F{Last commit within heartbeat interval?}
    F -->|Yes| G[✅ Alive — do nothing]
    F -->|No| H{Warnings remaining?}
    H -->|Yes| I[📝 Write a 'warning issued' commit -<br/>no email is sent at this stage]
    H -->|No| J[📮 Verify SMTP, checkpoint each accepted email,<br/>then write the terminal commit]
```

> **Important:** Warning steps create a commit in the repo; they do **not** send you an email. If you want to be notified the countdown is in progress, watch the repo's commit history or the Actions runs.

## 🛡️ Privacy & Security Features

### 🔒 **Maximum Privacy**
- **Private Repository:** Your configuration stays confidential
- **Services used:** GitHub hosts the code and authenticated activity records. Your configured SMTP provider receives the messages and delivers them to the destination mail systems.
- **Self-Hosted Option:** Run on your own GitHub Actions runner for ultimate privacy
- **No Data Collection:** We don't see or store anything

### 🔐 **Security Best Practices**
- Uses app passwords (not your main email password)
- Environment variables for sensitive data
- 100% pytest-covered Python with explicit error handling on every git/SMTP boundary
- Git-based authentication (no API keys stored)
- Templates read only explicitly mapped values. Git uses a repository-scoped transport header kept outside the checkout.

## 📈 Advanced Usage

### Custom Schedules
Edit `.github/workflows/dms.yaml` to change checking for activity frequency (not to be confused with the heartbeat interval):

```yaml
# Every day at 9 AM UTC (default)
schedule:
  - cron: '0 9 * * *'

# Every Monday at 6 PM UTC  
schedule:
  - cron: '0 18 * * 1'
```

### Environment Variables for Dynamic Content

Put only the names your templates need in the DMS_TEMPLATE_VALUES JSON secret. A local invocation also accepts explicitly prefixed variables such as DMS_TEMPLATE_BACKUP_CONTACT. For example, these names could be used in templates:

```
LAPTOP_PASSWORD=your_password
SECRET_LOCATION=safe_deposit_box_123
BACKUP_CONTACT=trusted_friend@email.com
IMPORTANT_DOCUMENTS=location_details
```

## 🎯 Example Scenarios

### The Active Developer
```
HEARTBEAT_INTERVAL = 168   # 1 week (commits regularly)
NUMBER_OF_WARNINGS = 1     # One warning is sufficient
ARMED = true               # Live operation
```

### The Regular User  
```
HEARTBEAT_INTERVAL = 336   # 2 weeks (recommended)
NUMBER_OF_WARNINGS = 2     # Standard warnings (recommended)
ARMED = false              # Testing phase
```

### The Cautious User
```
HEARTBEAT_INTERVAL = 168   # 1 week
NUMBER_OF_WARNINGS = 4     # Multiple chances if forgetful
ARMED = true
```

## 🆚 Comparison with Alternatives

| Feature           | This Project                                       | Paid Services              | DIY Solutions          |
| ----------------- | -------------------------------------------------- | -------------------------- | ---------------------- |
| **Cost**          | 🆓 FREE                                             | 💰 Monthly Fees             | 🔧 Time investment      |
| **Privacy**       | 🔒 100% Private                                     | 👁️ Data collection concerns | 🛡️ Depends on setup     |
| **Reliability**   | ⚡ GitHub's 99.9% uptime or your self-hosted runner | 📊 Varies                   | 🎲 Your server's uptime |
| **Setup Time**    | ⏱️ 5 minutes                                        | 📄 Forms + payment          | 🔨 Hours/days           |
| **Customization** | 🎨 Extensive (also on your repository)              | 📋 Templates only           | 🎯 Full control         |
| **Testing**       | ✅ Built-in                                         | 💸 Often costs extra        | 🧪 You build it         |

## 🤝 Contributing

Want to improve this project? 

1. Fork the repository
2. Create a feature/issue/bug branch
3. Add your features/fixes
4. Submit a pull request

**Ideas for contributions:**
- Any bug fixes or improvements (PRs welcome)
- Support for additional email providers if needed (currently supports 11 providers across 18 domain aliases)
- Slack/Discord notifications (On your repository)
- Mobile app integration (On your repository)
- Webhook support (On your repository)
- Advanced scheduling options (On your repository)

## 📜 License

MIT License - Open source for everyone's benefit.

## ⚠️ Legal Disclaimer

This is a software tool, not legal advice. For actual wills and legal matters, please consult with qualified professionals. This tool is designed to help with personal communications and reminders, not replace proper legal documentation.

---

**Remember:** This tool ensures your important communications reach the right people when you cannot deliver them yourself.

*Built with care for when it matters most*
