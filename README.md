# Four Eyes: expense approvals where no one can approve their own

[![CI](https://github.com/fardanahmed/four-eyes/actions/workflows/ci.yml/badge.svg)](https://github.com/fardanahmed/four-eyes/actions/workflows/ci.yml)

A Django app for claiming money back. Staff send in an expense, someone else approves it, and a third person pays it. The name is the business rule: every payment is seen by more than one pair of eyes. It used to be called PBAC.

![An expense waiting for a decision, shown as a receipt next to the approve and reject buttons](docs/decide.png)

## The rules

| Step | Permission | Also needed |
| --- | --- | --- |
| Approve or reject | `can_approve_expense` | It is not your own expense. A rejection needs a reason. |
| Mark as paid back | `can_reimburse_expense` | It is not your own expense, and you did not approve it. |

- **They live in one place.** `Expenses.why_not()` decides, and the pages and the buttons both ask it. Superusers follow the same rules.
- **A decision is final.** The update only goes through while the status is still the old one, so when two people press a button at once, one wins and the other is told.
- **Everything is on record.** Each step is saved with who did it, when, and their note. The Django admin can read the history but not change it, and it cannot change a status.
- **You see what is yours.** Staff see their own expenses. Approvers and payers see all of them. Someone else's expense answers 404, not 403.

## Try it

```bash
git clone https://github.com/fardanahmed/four-eyes.git
cd four-eyes
python -m venv venv
source venv/bin/activate      # Windows: venv\Scripts\activate
pip install -r requirements.txt
python manage.py migrate
python manage.py demo         # four made-up people and six expenses
python manage.py runserver    # http://127.0.0.1:8000
```

`demo` prints the logins. Sign in as `bilal@example.com` to approve, and as `noor@example.com` to pay. Then try to approve Bilal's own lunch.

For a real start, use `python manage.py createsuperuser` instead of `demo`, and add people in `/admin/`.

![The list of expenses with totals for each status](docs/list.png)

## Tests

```bash
python manage.py test
```

24 tests cover the rules, two people deciding at the same moment, who sees what, the forms and the admin. They run on every change.

## Running it for real

Set `SECRET_KEY` and `ALLOWED_HOSTS` (separated by spaces). Without `SECRET_KEY` the app runs in local mode, with debug pages on. With it, HTTPS is required and cookies are secure. Password reset needs Django's `EMAIL_HOST` settings, and the server has to serve the files from `collectstatic`.

Not built: receipt uploads, more than one currency, and approval limits by amount. The database is SQLite.

## Stack

Python, Django 5.2, SQLite, Django templates, plain CSS.

## License

MIT, see [LICENSE](LICENSE).
