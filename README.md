# Four Eyes: expense approvals where no one can approve their own

[![CI](https://github.com/fardanahmed/four-eyes/actions/workflows/ci.yml/badge.svg)](https://github.com/fardanahmed/four-eyes/actions/workflows/ci.yml)

A Django app for claiming money back. Staff send in an expense, someone else approves it, and a third person pays it. The name is the business rule: every payment is seen by more than one pair of eyes. It used to be called PBAC.

![An expense slip. Amir signs to approve his own taxi fare, the signature is struck out and refused. Then his team lead Bilal signs and it is approved.](docs/own-expense.gif)

## The rules

- **Approving or rejecting** needs the permission `can_approve_expense`. It can't be your own expense, or one you entered for somebody. A rejection needs a reason.
- **Paying it back** needs `can_reimburse_expense`. It can't be your own expense, or one you entered or approved. So when the only payer enters a claim for somebody, a second payer is needed.
- **They live in one place.** `Expenses.why_not()` decides, and the pages and the buttons both ask it. Superusers follow the same rules.
- **A decision is final.** The update only goes through while the status is still the old one, so when two people press a button at once, one wins and the other is told.
- **Everything is on record.** Each step is saved with who did it, when, and their note. An expense cannot be edited after it was sent in, not even in the Django admin, so people decide on what was really claimed.
- **A double click is one claim.** The same amount, date and text from the same person is refused while the first one stands. The database checks it too, for two that arrive at the same moment.
- **You see what is yours.** Staff see their own expenses. Approvers and payers see all of them. Someone else's expense answers 404, not 403.

## Try it

**[Open the live demo](https://fardanahmed.github.io/four-eyes/demo/)**, or [see on one page what it is about](https://fardanahmed.github.io/four-eyes/). Pick one of four people, then send in, approve, reject or pay. No account and no password. The first visit loads about 8 MB.

![An expense waiting for a decision, shown as a receipt next to the approve and reject buttons](docs/decide.png)

It is the app in this repository, not a copy. Django runs inside your browser on [Pyodide](https://pyodide.org), with its own SQLite database, so what you enter stays in your tab. [demo/browser.py](demo/browser.py) is all that sits between the page and the app.

To run it on your own computer:

```bash
git clone https://github.com/fardanahmed/four-eyes.git
cd four-eyes
python -m venv venv
source venv/bin/activate      # Windows: venv\Scripts\activate
pip install -r requirements.txt
python manage.py migrate
python manage.py demo         # four made-up people and seven expenses
python manage.py runserver    # http://127.0.0.1:8000
```

`demo` prints the logins. Sign in as `bilal@example.com` to approve, and as `noor@example.com` to pay. Then try to approve Bilal's own lunch.

For a real start, use `python manage.py createsuperuser` instead of `demo`, and add people in `/admin/`.

![The list of expenses with totals for each status](docs/list.png)

## Tests

```bash
python manage.py test
```

39 tests cover the rules, two people deciding at the same moment, who sees what, the forms, a forgotten password and the admin. They run on every change, on SQLite and on PostgreSQL. One of them needs two connections at the same moment, so SQLite skips it.

So does a walk through the front page ([page/](page)) and the live demo in a real browser: all the roles, on a computer and a phone, in Chromium, Firefox and Safari's engine, with an accessibility scan of every page. To build and check both yourself:

```bash
pip install -r demo/requirements.txt
playwright install chromium firefox webkit
python demo/build.py    # writes dist/
python demo/check.py
```

## Running it for real

Set `SECRET_KEY` and `ALLOWED_HOSTS` (separated by spaces). Without `SECRET_KEY` the app runs in local mode, with debug pages on. With it, HTTPS is required and cookies are secure. That expects a proxy in front that sets `X-Forwarded-Proto` itself. Set `TIME_ZONE` to where the office is, for example `Asia/Karachi`. It decides which day is today, and a receipt dated later than today is refused. Without it the day is counted in UTC. Password reset needs Django's `EMAIL_HOST` settings, and the server has to serve the files from `collectstatic`.

Not built: receipt uploads, more than one currency, approval limits by amount, and a limit on wrong passwords.

The database is a SQLite file. For PostgreSQL, `pip install "psycopg[binary]"` and set `PGDATABASE`, with `PGHOST`, `PGUSER` and `PGPASSWORD` where they are needed.

## Stack

Python, Django 5.2 LTS, SQLite or PostgreSQL, Django templates, plain CSS. The live demo adds Pyodide and about 150 lines of JavaScript; the app itself has none.

## License

MIT, see [LICENSE](LICENSE). The two fonts have their own licences, which lie beside them. The photo on the front page is from the Library of Congress.
