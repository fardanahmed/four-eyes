from datetime import UTC, date, datetime, timedelta
from io import StringIO
from unittest.mock import patch

from django.contrib.auth.models import Permission
from django.core.exceptions import PermissionDenied, ValidationError
from django.core.management import CommandError, call_command
from django.db import connection
from django.db.models import ProtectedError
from django.test import TestCase, override_settings
from django.test.utils import CaptureQueriesContext, override_script_prefix
from django.urls import reverse
from django.utils import timezone

from .models import CustomUser, Expenses, Staff, StaleExpense


class Setup(TestCase):
    @classmethod
    def person(cls, name, *permissions):
        user = CustomUser.objects.create_user(f'{name}@example.com', 'test-pass-1', first_name=name.title())
        user.user_permissions.set(Permission.objects.filter(codename__in=permissions))
        Staff.objects.create(user=user, employee_id=name, hire_date=date(2025, 1, 1), position='Clerk')
        return user

    @classmethod
    def claim(cls, user, amount='25.00'):
        return Expenses.objects.create(staff=user.staff_profile, amount=amount, description='Taxi', date_incurred=date(2025, 2, 1))

    @classmethod
    def setUpTestData(cls):
        cls.employee = cls.person('employee')
        cls.approver = cls.person('approver', 'can_approve_expense')
        cls.payer = cls.person('payer', 'can_reimburse_expense')
        cls.both = cls.person('both', 'can_approve_expense', 'can_reimburse_expense')
        cls.expense = cls.claim(cls.employee)

    def press(self, user, action, expense=None, note='No receipt'):
        self.client.force_login(user)
        expense = expense or self.expense
        response = self.client.post(reverse('expense_act', args=[expense.id, action]), {'note': note})
        expense.refresh_from_db()
        return response


class RuleTests(Setup):
    def test_without_the_permission_nothing_changes(self):
        self.assertEqual(self.press(self.employee, 'approve').status_code, 403)
        self.assertEqual(self.press(self.payer, 'approve').status_code, 403)
        self.assertEqual(self.expense.status, 'pending')
        self.assertFalse(self.expense.events.exists())

    def test_the_whole_way_is_recorded_with_names(self):
        self.press(self.approver, 'approve', note='')
        self.press(self.payer, 'reimburse', note='')
        self.assertEqual(self.expense.status, 'reimbursed')
        self.assertEqual(
            list(self.expense.events.values_list('actor', 'action')),
            [(self.approver.pk, 'approve'), (self.payer.pk, 'reimburse')],
        )

    def test_nobody_decides_on_their_own_expense(self):
        own = self.claim(self.approver)
        self.assertEqual(self.press(self.approver, 'approve', own).status_code, 403)
        self.assertEqual(own.status, 'pending')

    def test_a_superuser_follows_the_same_rules(self):
        boss = CustomUser.objects.create_superuser('boss@example.com', 'test-pass-1')
        Staff.objects.create(user=boss, employee_id='boss', hire_date=date(2025, 1, 1), position='Owner')
        with self.assertRaises(PermissionDenied):
            self.claim(boss).act(boss, 'approve')

    def test_whoever_entered_it_for_someone_cannot_decide(self):
        self.expense.events.create(actor=self.approver, action='submit')
        self.assertEqual(self.press(self.approver, 'approve').status_code, 403)
        self.press(self.both, 'approve')
        self.assertEqual(self.expense.status, 'approved')

    def test_whoever_approved_cannot_also_pay(self):
        self.press(self.both, 'approve')
        self.assertEqual(self.press(self.both, 'reimburse').status_code, 403)
        self.assertEqual(self.expense.status, 'approved')
        self.press(self.payer, 'reimburse')
        self.assertEqual(self.expense.status, 'reimbursed')

    def test_a_decision_is_final(self):
        self.press(self.approver, 'reject')
        self.assertRedirects(self.press(self.approver, 'approve'), reverse('expense_detail', args=[self.expense.id]))
        self.assertEqual(self.expense.status, 'rejected')
        self.assertEqual(self.expense.events.count(), 1)

    def test_only_an_approved_expense_can_be_paid(self):
        self.press(self.payer, 'reimburse')
        self.assertEqual(self.expense.status, 'pending')

    def test_a_rejection_needs_a_reason(self):
        self.press(self.approver, 'reject', note='  ')
        self.assertEqual(self.expense.status, 'pending')
        self.press(self.approver, 'reject', note='Wrong date')
        self.assertEqual(self.expense.events.get().note, 'Wrong date')

    def test_two_people_at_once_only_one_wins(self):
        # Both opened the page while it was pending, so both hold the old status.
        first, second = Expenses.objects.get(pk=self.expense.pk), Expenses.objects.get(pk=self.expense.pk)
        first.act(self.approver, 'approve')
        with self.assertRaises(StaleExpense):
            second.act(self.both, 'reject', 'Too late')
        self.expense.refresh_from_db()
        self.assertEqual(self.expense.status, 'approved')
        self.assertEqual(self.expense.events.count(), 1)

    def test_a_link_cannot_decide(self):
        self.client.force_login(self.approver)
        self.assertEqual(self.client.get(reverse('expense_act', args=[self.expense.id, 'approve'])).status_code, 405)

    def test_an_unknown_action_is_not_found(self):
        self.assertEqual(self.press(self.approver, 'delete').status_code, 404)

    def test_people_with_expenses_cannot_be_deleted(self):
        with self.assertRaises(ProtectedError):
            self.employee.delete()


class PageTests(Setup):
    def page(self, user, name='expense_list', *args, **query):
        self.client.force_login(user)
        return self.client.get(reverse(name, args=args), query)

    def test_visitors_are_sent_to_log_in(self):
        for name, args in (('expense_list', []), ('expense_create', []), ('expense_detail', [self.expense.id])):
            url = reverse(name, args=args)
            self.assertRedirects(self.client.get(url), f"{reverse('login')}?next={url}")

    def test_staff_see_only_their_own(self):
        other = self.claim(self.payer, '999.00')
        self.assertNotContains(self.page(self.employee), '999.00')
        self.assertEqual(self.page(self.employee, 'expense_detail', other.id).status_code, 404)
        self.assertEqual(self.press(self.employee, 'approve', other).status_code, 404)
        self.assertContains(self.page(self.approver), '999.00')

    def test_buttons_follow_the_rules(self):
        self.assertContains(self.page(self.approver, 'expense_detail', self.expense.id), 'Approve $25.00')
        self.assertNotContains(self.page(self.employee, 'expense_detail', self.expense.id), 'Approve $25.00')
        self.assertContains(self.page(self.approver, 'expense_detail', self.claim(self.approver).id), 'your own expense')

    def test_filter_and_totals(self):
        self.claim(self.employee, '10.50')
        self.press(self.approver, 'approve')
        response = self.page(self.approver, status='approved')
        self.assertEqual([e.id for e in response.context['page']], [self.expense.id])
        self.assertContains(response, '$10.50')
        self.assertEqual(self.page(self.approver, status='nonsense').status_code, 200)

    def test_an_expense_can_be_sent_in(self):
        self.client.force_login(self.employee)
        data = {'amount': '12.40', 'date_incurred': timezone.localdate(), 'description': 'Parking'}
        self.client.post(reverse('expense_create'), data)
        made = Expenses.objects.get(description='Parking')
        self.assertEqual((made.staff.user, made.status, made.events.get().action), (self.employee, 'pending', 'submit'))

    def test_a_double_click_is_one_claim(self):
        self.client.force_login(self.employee)
        data = {'amount': '12.40', 'date_incurred': timezone.localdate(), 'description': 'Parking'}
        self.client.post(reverse('expense_create'), data)
        self.assertContains(self.client.post(reverse('expense_create'), data), 'already sent this one in')
        self.press(self.approver, 'reject', Expenses.objects.get(description='Parking'))
        self.client.force_login(self.employee)
        self.client.post(reverse('expense_create'), data)
        self.assertEqual(Expenses.objects.filter(description='Parking').count(), 2)

    def test_bad_input_is_refused(self):
        self.client.force_login(self.employee)
        good = {'amount': '12.40', 'date_incurred': timezone.localdate(), 'description': 'Bad'}
        for wrong in ({'amount': '0'}, {'amount': '-5'}, {'date_incurred': timezone.localdate() + timedelta(days=1)}, {'description': ''}):
            self.assertEqual(self.client.post(reverse('expense_create'), good | wrong).status_code, 200)
        self.assertFalse(Expenses.objects.filter(description='Bad').exists())

    def test_a_slip_in_the_year_is_noticed(self):
        self.client.force_login(self.employee)
        page = self.client.post(reverse('expense_create'), {'amount': '9.50', 'date_incurred': '0027-01-05', 'description': 'Train'})
        self.assertContains(page, 'more than five years ago')
        self.client.force_login(CustomUser.objects.create_superuser('boss@example.com', 'test-pass-1'))
        entered = {
            'staff': self.employee.staff_profile.pk, 'amount': '9.50', 'date_incurred': '0027-01-05', 'description': 'Train',
            'events-TOTAL_FORMS': 0, 'events-INITIAL_FORMS': 0,
        }
        self.assertContains(self.client.post(reverse('admin:accounts_expenses_add'), entered), 'more than five years ago')
        self.assertFalse(Expenses.objects.filter(description='Train').exists())

    @override_settings(TIME_ZONE='Asia/Karachi')
    def test_today_follows_the_time_zone(self):
        # Half past one in the morning on the 25th in Karachi, still the 24th in UTC.
        self.client.force_login(self.employee)
        with patch('django.utils.timezone.now', return_value=datetime(2026, 12, 24, 20, 30, tzinfo=UTC)):
            for day, accepted in ((date(2026, 12, 25), True), (date(2026, 12, 26), False)):
                self.client.post(reverse('expense_create'), {'amount': '5', 'date_incurred': day, 'description': 'Tea'})
                self.assertEqual(Expenses.objects.filter(date_incurred=day).exists(), accepted)
            self.assertContains(self.page(self.employee, 'expense_detail', Expenses.objects.get(description='Tea').id), '25 Dec 2026, 01:30 PKT')

    def test_text_from_people_is_escaped(self):
        self.expense.description = '<script>alert(1)</script>'
        self.expense.save()
        self.assertNotContains(self.page(self.approver, 'expense_detail', self.expense.id), '<script>alert')


class AccountTests(Setup):
    def test_log_in_by_email_and_log_out(self):
        login = {'username': 'employee@example.com', 'password': 'test-pass-1'}
        self.assertEqual(self.client.post(reverse('login'), login | {'password': 'wrong'}).status_code, 200)
        self.assertRedirects(self.client.post(reverse('login'), login), reverse('expense_list'))
        self.assertContains(self.client.get(reverse('expense_list')), 'Log out')
        self.client.post(reverse('logout'))
        self.assertEqual(self.client.get(reverse('expense_list')).status_code, 302)

    def test_capitals_in_an_email_do_not_matter(self):
        login = {'username': 'Employee@Example.com', 'password': 'test-pass-1'}
        self.assertRedirects(self.client.post(reverse('login'), login), reverse('expense_list'))
        with self.assertRaises(ValidationError):
            CustomUser(email='EMPLOYEE@example.com', password='x').full_clean()

    def test_it_works_below_a_path(self):
        with override_script_prefix('/app/'):
            self.assertTrue(self.client.get('/expenses/').headers['Location'].startswith('/app/login/'))
            self.client.force_login(self.employee)
            self.assertContains(self.client.get('/expenses/999/'), 'href="/app/"', status_code=404)

    def test_the_admin_cannot_skip_the_rules(self):
        boss = CustomUser.objects.create_superuser('boss@example.com', 'test-pass-1')
        self.client.force_login(boss)
        url = reverse('admin:accounts_expenses_change', args=[self.expense.id])
        self.assertEqual(self.client.get(url).status_code, 200)
        changed = {
            'status': 'approved', 'staff': self.payer.staff_profile.pk, 'amount': '2500.00', 'description': 'Taxi', 'date_incurred': '2025-02-01',
            'events-TOTAL_FORMS': 0, 'events-INITIAL_FORMS': 0,
        }
        self.assertEqual(self.client.post(url, changed).status_code, 403)
        self.client.post(reverse('admin:accounts_expenses_add'), changed)
        entered = Expenses.objects.get(amount=2500)
        self.assertEqual((entered.status, entered.events.get().actor), ('pending', boss))
        self.expense.refresh_from_db()
        self.assertEqual((self.expense.status, self.expense.staff, self.expense.amount), ('pending', self.employee.staff_profile, 25))

    def test_the_admin_asks_the_database_as_often_with_more_people(self):
        self.client.force_login(CustomUser.objects.create_superuser('boss@example.com', 'test-pass-1'))
        url = reverse('admin:accounts_expenses_add')
        self.client.get(url)  # the first visit also fills Django's cache of content types
        with CaptureQueriesContext(connection) as before:
            self.client.get(url)
        for name in ('one', 'two', 'three'):
            self.person(name)
        with self.assertNumQueries(len(before)):
            self.client.get(url)

    def test_the_admin_can_add_staff(self):
        self.client.force_login(CustomUser.objects.create_superuser('boss@example.com', 'test-pass-1'))
        new = CustomUser.objects.create_user('new@example.com', 'test-pass-1')
        self.client.post(reverse('admin:accounts_staff_add'), {'user': new.pk, 'employee_id': 'N1', 'hire_date': '2025-01-01', 'position': 'Clerk'})
        self.assertTrue(Staff.objects.filter(user=new).exists())


class DemoTests(TestCase):
    @override_settings(DEBUG=True)
    def test_the_demo_fills_an_empty_database_once(self):
        call_command('demo', stdout=StringIO())
        self.assertEqual(set(Expenses.objects.values_list('status', flat=True)), {'pending', 'approved', 'rejected', 'reimbursed'})
        with self.assertRaises(CommandError):
            call_command('demo', stdout=StringIO())

    def test_the_demo_never_runs_in_production(self):
        with self.assertRaises(CommandError):
            call_command('demo', stdout=StringIO())
