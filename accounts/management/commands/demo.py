from datetime import timedelta

from django.conf import settings
from django.contrib.auth.models import Permission
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.utils import timezone

from accounts.models import Customer, CustomUser, Expenses, Staff

PASSWORD = 'demo-only-password'
PEOPLE = [
    # email, first name, last name, position, permission
    ('amir@example.com', 'Amir', 'Shah', 'Technician', None),
    ('sana@example.com', 'Sana', 'Malik', 'Sales', None),
    ('bilal@example.com', 'Bilal', 'Khan', 'Team lead', 'can_approve_expense'),
    ('noor@example.com', 'Noor', 'Ahmed', 'Accounts', 'can_reimburse_expense'),
]
EXPENSES = [
    # who, amount, what, days ago, steps. The first step is there when somebody else entered it.
    ('amir', '38.50', 'Taxi to the client and back', 1, []),
    ('sana', '212.00', 'Two nights near the trade fair', 3, []),
    ('bilal', '64.20', 'Team lunch after the release', 4, []),
    ('sana', '26.40', 'Courier to the trade fair', 5, [('noor', 'submit', 'The receipt came by post'), ('bilal', 'approve', '')]),
    ('amir', '17.90', 'Network cable, 20 metres', 6, [('bilal', 'approve', '')]),
    ('sana', '9.75', 'Parking', 8, [('bilal', 'approve', ''), ('noor', 'reimburse', '')]),
    ('amir', '140.00', 'Headphones', 12, [('bilal', 'reject', 'Please order these through the office.')]),
]


class Command(BaseCommand):
    help = 'Fills an empty local database with four made-up people and their expenses.'

    @transaction.atomic
    def handle(self, *args, **options):
        if not settings.DEBUG:
            raise CommandError('This makes accounts with a public password, so it only runs in local mode.')
        if CustomUser.objects.exists():
            raise CommandError('There are users already. Delete db.sqlite3 and migrate to start again.')
        CustomUser.objects.create_superuser('admin@example.com', PASSWORD)
        customer = Customer.objects.create(name='Harbour Clinic', email='office@example.com')
        today, people = timezone.localdate(), {}
        for number, (email, first, last, position, permission) in enumerate(PEOPLE, 1):
            user = CustomUser.objects.create_user(email, PASSWORD, first_name=first, last_name=last)
            Staff.objects.create(user=user, employee_id=f'E{number:03}', position=position, hire_date=today - timedelta(days=400))
            if permission:
                user.user_permissions.add(Permission.objects.get(codename=permission))
            people[first.lower()] = user
        for who, amount, what, days, steps in EXPENSES:
            expense = Expenses.objects.create(
                staff=people[who].staff_profile, amount=amount, description=what, date_incurred=today - timedelta(days=days),
                customer=customer if 'client' in what else None,
            )
            if not steps or steps[0][1] != 'submit':
                steps = [(who, 'submit', ''), *steps]
            (by, _, note), *steps = steps
            expense.events.create(actor=people[by], action='submit', note=note)
            for actor, action, note in steps:
                expense.act(people[actor], action, note)
        self.stdout.write(f'Password for everyone: {PASSWORD}')
        for email in ['admin@example.com', *(person[0] for person in PEOPLE)]:
            self.stdout.write(f'  {email}')
