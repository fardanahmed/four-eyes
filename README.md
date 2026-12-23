# PBAC: expense approvals behind one permission

A small Django app. Staff expenses wait in a list, and only a user with the `can_approve_expense` permission can approve or reject them.

## What it does

- **Sign-in by email.** A custom user model and login backend replace Django's usernames.
- **One permission guards the decision.** A signed-in user without it gets a 403. A visitor is sent to the login page.
- **A decision is final.** Only a pending expense can be approved or rejected.
- **Password reset** uses Django's own flow and templates.
- **Records are entered in the Django admin**: users, staff profiles, customers and expenses.

## What it does not do

- It does not save who approved an expense, or when.
- An approver can approve their own expense.
- Every signed-in user sees every expense.
- `Reimbursed` exists as a status, but no screen sets it outside the admin.
- The access rule is a Django permission. There is no separate policy engine.
- The settings are for local use: `DEBUG` is on and the secret key is the development one.

## Data model

```mermaid
erDiagram
    CustomUser ||--o| Staff : has_profile
    Staff ||--o{ Expenses : claims
    Customer |o--o{ Expenses : linked_to
```

## Run it

```bash
git clone https://github.com/fardanahmed/pbac.git
cd pbac
python -m venv venv
source venv/bin/activate      # Windows: venv\Scripts\activate
pip install -r requirements.txt
python manage.py migrate
python manage.py createsuperuser
python manage.py runserver    # http://127.0.0.1:8000
```

Sign in at `/admin/` to add staff and expenses, and to give a user the approval permission.

## Tests

```bash
python manage.py test
```

Six tests cover the email login, the redirect for visitors, the 403 without the permission, approving, rejecting, and that a decision cannot be changed.

## Stack

Python, Django 5.2, SQLite, Django templates.

## License

MIT, see [LICENSE](LICENSE).
