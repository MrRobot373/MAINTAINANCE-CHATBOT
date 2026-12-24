# Admin guide

Admins can do everything engineers can, and also manage accounts, API keys and context.

## First steps on a new site

1. Sign in with the `ADMIN_USERNAME` and `ADMIN_PASSWORD` set on the server, then change the password on your profile.
2. Add an NVIDIA key and test it (below).
3. Create accounts for your team. Make a second admin, so one lost password does not lock you out.
4. Add vehicles and manuals: see the [engineer guide](engineer-guide.md).

## Accounts

![Accounts page](images/accounts.webp)

Enter a name, username, temporary password and role. Pass the password on in person or by phone. They replace it the
first time they sign in.

| Task | How | Effect |
| --- | --- | --- |
| Change a role | Pick the role, press **Save** | Applies at once |
| Someone leaves | Untick **Active**, press **Save** | Signed out at once and cannot sign in |
| Forgotten password | **Reset password** | Signed out, and must choose a new one |

The site always keeps at least one active admin. Accounts are deactivated, not deleted.

## API keys and model

![API keys page](images/api-keys.webp)

1. Create a key at [build.nvidia.com](https://build.nvidia.com).
2. Under **API keys**, give it a name, paste it and press **Add key and use it**.
3. Press **Test connection**.

Keys are encrypted and only the last four characters are shown. You can keep several and switch with **Use**. Deleting a
key here does not cancel it at NVIDIA.

**Model.** Clear the box to see what NVIDIA offers. Not every model can chat, so test after changing. Leave *Let the
model think* off unless answers to hard faults are too shallow: it can delay the start of an answer by up to a minute.

**Problems.** People never see technical errors; they get text from the manuals instead. The top of this page shows how
many questions got no AI answer today, and the latest reason:

| Reason | What to do |
| --- | --- |
| Rejected the API key | Add a new key |
| Request limit was reached | Wait, or raise the limit on the NVIDIA account |
| No credits left | Top up the NVIDIA account |
| Model not available, or retired | Choose another model |
| Too slow | Choose a faster model, or turn thinking off |
| Key cannot be read | `SECRET_KEY` changed on the server. Delete the key and add it again |

## Context

Context is what the AI is given with each question.

![Context page](images/context.webp)

| Setting | Start with | Change it when |
| --- | --- | --- |
| Workshop rules | Empty | You want the same rule in every answer, such as *Give torque in Nm* |
| Sources per answer | 6 | Raise it if answers miss things that are in the manual; lower it for speed |
| How closely sources must match | Normally | *Loosely* if too little is found, *Closely* if off-topic pages appear |
| Earlier messages to remember | 10 | Lower it to use less of your NVIDIA allowance |

**Preview** shows what would be sent for any vehicle, role and question. If an answer is wrong, look here first:

- The right page is **not listed**: the problem is the manual or the settings. Check that the manual is uploaded and
  readable, then raise the number of sources.
- The right page **is listed**: the problem is the model. Try another one, or add a workshop rule.

## Limits

By default a person can ask 12 questions a minute, and everyone together 1,000 a day. These are set on the server: see
the [operations guide](operations.md).

## Privacy

Each question, recent messages in that chat, the matching manual extracts, vehicle notes and workshop rules are sent to
NVIDIA. Names, usernames and passwords are not, unless someone types them.
