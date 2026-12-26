# Security

What protects GreenOrb's data and the product, the settings to make once, and what to do when something goes wrong.

**Found a weakness?** Use *Security → Report a vulnerability* on GitHub. Please don't open a public issue.

## What could go wrong, and what stands in the way

| Somebody tries to… | What stops them |
| --- | --- |
| **Copy the whole database** | There is no public download: the spreadsheet export is for reviewers. One visitor can open 800 company and report pages a day (`DAILY_DETAIL_LIMIT`), 120 requests a minute. Visitors are counted by the address the website's host reports; with `ORIGIN_SECRET` set, nobody can make one up. |
| **Go around the website** and call the API server itself | With `ORIGIN_SECRET` set, the API answers only what comes through the website, which adds the secret to every request; everybody else gets 403. |
| **Read what is not public** | Held and rejected figures, reports filed under the wrong company, notes, error texts, file paths, author names and the job queue never leave the server for a visitor. Not "hidden on the page": they are not in the answer. |
| **Change a figure** | Every change needs the reviewer token. Wrong tokens are counted on every endpoint: ten in 15 minutes, then none are tried. The browser keeps a session that expires after 12 hours, never the token. Every change is recorded in `esg.audit_log`; a deleted report is kept there in full. |
| **Slip a wrong figure in through a report** | A new figure is held by the database until the checks have passed it: its page has to prove it, the report has to be the company's own, and a second reader must not object. An old copy of the worker cannot lift a hold. |
| **Use the reading robot to reach a private machine** | Links are followed to public internet addresses and the usual web ports only. The address is checked once and then used, so a name cannot change its mind in between. |
| **Listen in between the API and the database** | The connection is encrypted *and* the database server's certificate is checked, from the API and from the worker. |
| **Get in through a package or a GitHub action** | Packages are installed from lock files with their checksums, actions by their exact commit. Jobs can only read the repository. The database address and the AI keys are given to the steps that use them, not to the step that installs packages. |
| **Run script in a visitor's browser** | The pages allow scripts only from the site itself (Content Security Policy), cannot be framed, and never insert text from a report as HTML. Text that a spreadsheet would run as a formula is neutralised in exports. |
| **Use up the AI allowance** | 10 questions a minute and 40 a day for one visitor, 400 a day for everybody together (`ASK_DAILY_TOTAL`). |
| **Destroy the data** | `python -m greenorb_worker backup` writes a copy to your own computer, `restore` puts it into an empty database. |

A public website can always be read page by page by somebody patient enough. The limits make that slow and visible;
they cannot make it impossible.

## Settings to make once

1. **The shared secret.** Make one: `node -e "console.log(require('crypto').randomBytes(32).toString('hex'))"`
   1. Vercel → project → Settings → Environment Variables: `ORIGIN_SECRET`, for Production and Preview. Redeploy.
   2. Then Render → service → Environment: `ORIGIN_SECRET`, the same value.

   In this order the site keeps working all the time: until the API knows the secret it ignores the header.
2. **Vercel → Firewall:** turn on *Bot Protection* (challenge) and *AI Bots* (deny). Both are free.
3. **GitHub → Settings → Advanced Security:** Dependabot alerts, Dependabot security updates, secret scanning and push
   protection. **→ Rules:** nobody, not even you, pushes to `master` without a pull request and green checks.
4. **GitHub, Vercel, Render, Neon, Groq, Google:** two-factor sign-in on each account. Whoever has one of these accounts
   has the data, whatever the code does.
5. **A copy of the database**, once a week and before every big change:
   `python -m greenorb_worker backup`. Keep it off the internet: it holds figures that are not public.
6. **The repository.** While it is public, so is everything ever committed to it and every log of its workflows. The
   workflows print counts and names of public companies, never the text of pages. If that is not what you want, make
   the repository private; the workflows then use the plan's monthly minutes.

## When a key or token leaks

Assume it is used already. Removing it from the code is not enough: the history keeps it.

| What | Where to replace it | Then |
| --- | --- | --- |
| Reviewer token | Render → Environment → `ADMIN_TOKEN` | Every session ends by itself, because sessions are signed with it. Look through `esg.audit_log`. |
| Database password | Neon → Roles → Reset password | New `DATABASE_URL` in Render, in GitHub (Actions secrets) and in `worker\.env` on the computer. |
| Groq or Google key | Their console → delete the key, make a new one | Render, GitHub secrets and `worker\.env`. Restrict a Google key to the Gemini API. |
| `ORIGIN_SECRET` | Vercel first, redeploy, then Render | Visitors get errors for the minutes in between; choose a quiet hour. |

## For whoever changes the code

- An answer for a visitor is built from an allow-list (`PUBLIC_REPORT` in `reports.js`, the `esg.public_*` views), never
  by removing fields from a row.
- SQL text never contains a value from a request. Every input passes a zod schema first.
- A new check of figures: raise `VERSION` in `worker/greenorb_worker/audit.py`.
- `Backend/test/security.test.js` and `worker/tests/test_fetch_safety.py` play the attacks above. A new weakness gets a
  test there first.
