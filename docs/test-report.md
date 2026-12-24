# Test report

Date: 24 December 2026. Result: **every check passes** after the fixes listed below.

| Suite | Checks | Result |
| --- | --- | --- |
| Automated tests (`pytest`) | 120 | Pass |
| Search quality (`python -m evals.run`) | 30 questions | Right record first 92%, in the top four 100%, off-topic rejected 100% |
| Browser: accounts and roles | 26 | Pass |
| Browser: vehicles, manuals, fault records | 23 | Pass |
| Browser: chat, API keys, context | 29 | Pass |
| Harsh conditions | 16 | Pass |

The browser and harsh-condition checks were run against real servers with new databases. The chat checks used live
NVIDIA models and a 273-page manual. They were one-off scripts and are not in the repository; the first two suites are,
and run on every pull request.

## What was covered

**Accounts and roles.** Sign-in, wrong and repeated passwords, returning to the page asked for, creating each role,
duplicate usernames, forced password change, profile, password change, what each role can and cannot open, role change,
reset, deactivate and reactivate, keeping the last admin, sign-out.

**Vehicles, manuals and fault records.** Add, edit, filter and delete vehicles; photo upload and bad images; duplicates;
several manuals at once; progress; scans, wrong file types; deleting manuals; adding, finding and deleting fault
records; sample vehicles.

**Chat.** Figures quoted from the manual, citations opening the right page, the viewer, follow-ups, copy, stop, new chat,
reload, separate chats per vehicle, off-topic questions, Hindi, attempts to extract the instructions, markup in
questions, phone layout, expired sessions.

**API keys and context.** No key, malformed key, add, hide, switch, delete, connection test, unknown model, workshop rules
reaching the AI, settings, preview, usage count.

**Harsh conditions.** 200 questions from 25 people at once (slowest 0.9 s, without AI writing time); 60 long answers at
once; the AI dropping out, rejecting the key and being unreachable; restart; crash during indexing; question limit; path
tricks; forged requests; security headers; restoring a copy of the data folder.

**Accessibility.** Automated WCAG 2.1 A and AA checks on the sign-in, vehicle list, manage, chat, accounts, profile, API
keys and context pages. The large model name behind the picture was excluded: it is decoration, and the name is repeated
in the page heading.

## Problems found and fixed

| Problem | Fix |
| --- | --- |
| The site stopped responding while 16 or more answers were being written | More server threads; now instant with 60 |
| The search-quality command failed, which also failed the pull request's checks | Command corrected |
| No way back in if the only admin forgot their password | Added `python -m maintbot.reset_password` |

## Not tested

- A deployment on Render.
- A customer's own NVIDIA key. Tests used a shared NVIDIA connection, and rejected keys were simulated.
- Browsers other than Chromium, and physical phones.
- Screen readers used by a person. The automated checks find only some accessibility problems.
- Whether repair advice is right in general. A few figures were compared with the manual pages; a qualified person
  should review answers for your vehicles before relying on them.
