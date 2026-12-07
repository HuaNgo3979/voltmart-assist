# Security policy

## Supported versions

VoltMart Assist is a proof of concept with no stable release yet. Only the latest commit on the `main` branch is
supported. There are no maintained release branches, and fixes are made on `main` only.

## Reporting a vulnerability

Please report security problems privately. Do not open a public issue, pull request or discussion about them.

1. Open this repository on GitHub and go to the **Security** tab.
2. Choose **Report a vulnerability**. This opens a private security advisory that only you and the maintainer can see
   (GitHub private vulnerability reporting).
3. Describe the problem: what is affected (file, endpoint or page), the steps to reproduce it, what an attacker could
   do with it, and any fix you suggest. Use fictional data only. Never include real personal data, real API keys or
   other secrets in a report.

If the **Report a vulnerability** button is not shown, open a public issue that only asks for a private way to contact
the maintainer, with no details of the problem.

This is a personal project maintained on a best-effort basis, so there is no fixed response time. Replies and progress
updates happen in the private advisory. If you would like to be credited when a fix is published, say so in your
report.

## Safe use: run it on your own computer only

> [!WARNING]
> Run VoltMart Assist only on `127.0.0.1`, your own computer. Never expose `/staff`, `/lab` or the admin API to the
> internet, or to any network you do not fully control, until staff authentication exists.

The proof of concept has no login for staff or administrators. Anyone who can reach the server can:

- read every handover ticket and chat transcript, and change, reassign or resolve tickets under any staff name;
- download every database table as a CSV file (`/api/export/...`);
- start or cancel evaluation runs (`/api/tests/...`), which can use up your Gemini quota and cost money;
- reload the data (`/api/admin/reload`);
- choose any customer in the chat and see that customer's orders, because the customer's identity comes from the
  browser.

There are also no rate limits, so a single script can flood the ticket queue.

To stay safe:

- Keep the default address. The server listens on `127.0.0.1` unless you pass `--host` or set `VOLTMART_HOST`. Do not
  set either to `0.0.0.0` or to a public address.
- Do not put the server behind a public reverse proxy, a router port forward or a tunnel service.
- Use only the fictional demo data or other test data. Do not load real customer data.
- Keep your Gemini API key in `.env`, which git ignores. Never commit or share `.env`. If a key leaks, revoke it in
  Google AI Studio or the Google Cloud console straight away and create a new one.
- Before you send any real data to an AI provider, check the provider's terms for how it uses that data.

## Known gaps (no need to report)

These gaps are already known and are on the roadmap in [README.md](README.md#roadmap):

- no staff login on `/staff`, `/lab` and the admin API;
- the customer's identity comes from the browser, and the default is the demo customer `CUST-0001`;
- the chat page lets anyone choose the engine and the prompt version, including prompt v1, which has no safety net;
- no rate limits;
- a handover promises an email update that nothing sends, and staff are not alerted;
- no privacy notice and no data-retention policy;
- personal-data redaction, the safety net and keyword search only cover English and Australian formats, and names,
  street addresses, dates of birth, bank details, non-Australian phone numbers and other ID numbers (including a
  passport, licence, Medicare or tax file number not written right after its type) are not redacted in any language;
- the reply audit, the safety net and the prompt-injection flags are pattern-based, so reworded messages can get
  through.

A report that shows a new way to exploit one of these gaps is still welcome.

## Scope

In scope: the code in this repository (`server.py`, `run_tests.py`, `voltmart/`, `static/` and `scripts/`), how it
handles personal data and secrets, and the guardrails described in the README. Examples:

- a way to see another customer's orders when the customer ID is set correctly;
- a link in a reply that gets past the link allow-list;
- personal data in a format the redactor claims to cover that reaches the model or the database unredacted;
- a way to make the server reveal the Gemini key, or read files outside the `static/` folder.

Out of scope: the known gaps above (unless the report shows something new), problems in Google's Gemini service
itself, and attacks that need someone who already controls the computer the server runs on.
