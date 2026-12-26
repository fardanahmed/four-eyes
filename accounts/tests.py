import re
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, date, datetime, timedelta
from io import StringIO
from unittest import skipUnless
from unittest.mock import patch

from django.contrib.auth.models import Permission
from django.core import mail
from django.core.exceptions import PermissionDenied, ValidationError
from django.core.management import CommandError, call_command
from django.db import IntegrityError, connection
from django.db.models import ProtectedError
from django.test import TestCase, TransactionTestCase, override_settings
from django.test.utils import CaptureQueriesContext, override_script_prefix
from django.urls import reverse
from django.utils import timezone
from django.utils.crypto import get_random_string

from .models import Customer, CustomUser, Expenses, Staff, StaleExpense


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

    def test_whoever_entered_it_for_someone_cannot_pay_it(self):
        self.expense.events.create(actor=self.payer, action='submit')
        self.press(self.approver, 'approve')
        refused = self.press(self.payer, 'reimburse')
        self.assertContains(refused, 'You entered this expense. Someone else has to pay it.', status_code=403)
        self.assertEqual(self.expense.status, 'approved')
        self.press(self.both, 'reimburse')
        self.assertEqual(self.expense.status, 'reimbursed')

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
        self.assertContains(self.client.get(reverse('expense_detail', args=[self.expense.id])), 'Wrong date')

    def test_a_note_is_cut_to_what_fits(self):
        self.press(self.approver, 'reject', note='x' * 301)
        self.assertEqual(self.expense.events.get().note, 'x' * 300)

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

    def test_people_and_customers_with_expenses_cannot_be_deleted(self):
        self.expense.customer = Customer.objects.create(name='Harbour Clinic', email='office@example.com')
        self.expense.save()
        for one in (self.employee, self.expense.customer):
            with self.assertRaises(ProtectedError):
                one.delete()


class PageTests(Setup):
    def page(self, user, name='expense_list', *args, **query):
        self.client.force_login(user)
        return self.client.get(reverse(name, args=args), query)

    def test_visitors_are_sent_to_log_in(self):
        for name, args in (('expense_list', []), ('expense_create', []), ('expense_detail', [self.expense.id])):
            url = reverse(name, args=args)
            self.assertRedirects(self.client.get(url), f"{reverse('login')}?next={url}")
        url = reverse('expense_act', args=[self.expense.id, 'approve'])
        self.assertRedirects(self.client.post(url), f"{reverse('login')}?next={url}")

    def test_staff_see_only_their_own(self):
        other = self.claim(self.payer, '999.00')
        self.assertNotContains(self.page(self.employee), '999.00')
        self.assertEqual(self.page(self.employee, 'expense_detail', other.id).status_code, 404)
        self.assertEqual(self.press(self.employee, 'approve', other).status_code, 404)
        self.assertContains(self.page(self.approver), '999.00')

    def test_buttons_follow_the_rules(self):
        self.assertContains(self.page(self.approver, 'expense_detail', self.expense.id), 'Approve $25.00')
        waiting = self.page(self.employee, 'expense_detail', self.expense.id)
        self.assertNotContains(waiting, 'Approve $25.00')
        self.assertContains(waiting, 'Waiting for someone to decide.')
        self.assertContains(self.page(self.approver, 'expense_detail', self.claim(self.approver).id), 'your own expense')
        self.press(self.approver, 'approve')
        self.assertContains(self.page(self.approver, 'expense_detail', self.expense.id), 'Approved. Waiting to be paid back.')
        self.press(self.payer, 'reimburse')
        # The same words in the message, on the stamp and in the history.
        self.assertContains(self.page(self.payer, 'expense_detail', self.expense.id), 'Paid back', 3)

    def test_filter_and_totals(self):
        self.claim(self.employee, '10.50')
        self.press(self.approver, 'approve')
        response = self.page(self.approver, status='approved')
        self.assertEqual([e.id for e in response.context['page']], [self.expense.id])
        self.assertContains(response, '$10.50')
        self.assertEqual(self.page(self.approver, status='nonsense').status_code, 200)

    def test_a_long_list_comes_in_pages(self):
        for more in range(25):
            self.claim(self.employee, 100 + more)
        self.press(self.approver, 'approve')
        first = self.page(self.employee, status='pending')
        self.assertNotContains(first, 'Older')
        self.claim(self.employee, 200)
        first = self.page(self.employee, status='pending')
        self.assertEqual(len(first.context['page']), 25)
        self.assertContains(first, '<a href="?status=pending&page=2">Older</a>', html=True)
        second = self.page(self.employee, status='pending', page=2)
        self.assertEqual([expense.status for expense in second.context['page']], ['pending'])

    def test_without_a_staff_profile_nothing_can_be_sent_in(self):
        visitor = CustomUser.objects.create_user('visitor@example.com', 'test-pass-1')
        self.assertNotContains(self.page(visitor), 'Add an expense')
        self.assertContains(self.client.get(reverse('expense_create'), follow=True), 'no staff profile yet')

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

    def test_another_refusal_of_the_database_is_not_hidden(self):
        self.client.force_login(self.employee)
        data = {'amount': '12.40', 'date_incurred': timezone.localdate(), 'description': 'Parking'}
        with patch('accounts.views.ExpenseForm.save', side_effect=IntegrityError), self.assertRaises(IntegrityError):
            self.client.post(reverse('expense_create'), data)

    def test_the_same_claim_with_a_very_long_text_is_one_too(self):
        self.client.force_login(self.employee)
        # Random letters, so that nothing can make them short.
        data = {'amount': '12.40', 'date_incurred': timezone.localdate(), 'description': get_random_string(20_000)}
        self.client.post(reverse('expense_create'), data)
        self.assertContains(self.client.post(reverse('expense_create'), data), 'already sent this one in')
        self.assertEqual(Expenses.objects.filter(amount='12.40').count(), 1)

    def test_a_claim_entered_twice_in_the_admin_is_refused(self):
        self.client.force_login(CustomUser.objects.create_superuser('boss@example.com', 'test-pass-1'))
        again = {
            'staff': self.employee.staff_profile.pk, 'amount': '25.00', 'date_incurred': date(2025, 2, 1), 'description': 'Taxi',
            'events-TOTAL_FORMS': 0, 'events-INITIAL_FORMS': 0,
        }
        self.assertContains(self.client.post(reverse('admin:accounts_expenses_add'), again), 'already sent this one in')
        self.assertEqual(Expenses.objects.count(), 1)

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


@skipUnless(connection.vendor == 'postgresql', 'SQLite lets one write at a time.')
class SameMomentTests(TransactionTestCase):
    def test_a_claim_that_is_half_saved_counts(self):
        user = Setup.person('employee')
        self.client.force_login(user)
        claim = {'amount': '12.40', 'date_incurred': timezone.localdate(), 'description': 'Parking'}

        def send():
            try:
                return self.client.post(reverse('expense_create'), claim)
            finally:
                connection.close()

        other = connection.copy()
        other.set_autocommit(False)
        other.cursor().execute(
            'INSERT INTO accounts_expenses (staff_id, amount, date_incurred, description, status, created_at, updated_at)'
            " VALUES (%s, %s, %s, %s, 'pending', now(), now())", [user.staff_profile.pk, *claim.values()],
        )
        with ThreadPoolExecutor() as pool, connection.cursor() as cursor:
            answer = pool.submit(send)
            waits = False
            while not (waits or answer.done()):
                cursor.execute('SELECT FROM pg_locks WHERE NOT granted')
                waits = bool(cursor.fetchall())
            other.commit()
            other.close()
        self.assertTrue(waits, 'The second claim did not wait for the first.')
        self.assertContains(answer.result(), 'already sent this one in')
        self.assertEqual(Expenses.objects.count(), 1)


class AccountTests(Setup):
    def test_log_in_by_email_and_log_out(self):
        login = {'username': 'employee@example.com', 'password': 'test-pass-1'}
        self.assertEqual(self.client.post(reverse('login'), login | {'password': 'wrong'}).status_code, 200)
        self.assertRedirects(self.client.post(reverse('login'), login), reverse('expense_list'))
        self.assertContains(self.client.get(reverse('expense_list')), 'Log out')
        self.assertRedirects(self.client.get(reverse('login')), reverse('expense_list'))
        self.client.post(reverse('logout'))
        self.assertEqual(self.client.get(reverse('expense_list')).status_code, 302)

    def test_capitals_in_an_email_do_not_matter(self):
        login = {'username': 'Employee@Example.com', 'password': 'test-pass-1'}
        self.assertRedirects(self.client.post(reverse('login'), login), reverse('expense_list'))
        with self.assertRaises(ValidationError):
            CustomUser(email='EMPLOYEE@example.com', password='x').full_clean()

    def test_a_forgotten_password_can_be_replaced_once(self):
        self.assertContains(self.client.get(reverse('password_reset')), 'name="email"')
        self.client.post(reverse('password_reset'), {'email': 'employee@example.com'})
        link = re.search(r'http://testserver(/reset/\S+)', mail.outbox[0].body)[1]
        page = self.client.get(link, follow=True)
        self.assertContains(page, 'name="new_password1"')
        new = {'new_password1': 'a-longer-pass-2', 'new_password2': 'a-longer-pass-2'}
        self.assertRedirects(self.client.post(page.redirect_chain[-1][0], new), reverse('password_reset_complete'))
        self.assertTrue(self.client.login(username='employee@example.com', password='a-longer-pass-2'))
        self.assertContains(self.client.get(link, follow=True), 'This link no longer works')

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
        self.assertEqual((entered.status, entered.events.get().actor, entered.events.get().note), ('pending', boss, 'Entered in the admin'))
        self.assertEqual(self.client.post(reverse('admin:accounts_expenses_delete', args=[entered.id]), {'post': 'yes'}).status_code, 403)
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
        account = {'email': 'new@example.com', 'password1': 'a-longer-pass-2', 'password2': 'a-longer-pass-2', 'is_active': 'on'}
        self.assertContains(self.client.get(reverse('admin:accounts_customuser_add')), 'name="password1"')
        self.client.post(reverse('admin:accounts_customuser_add'), account)
        new = CustomUser.objects.get(email='new@example.com')
        profile = {'user': new.pk, 'employee_id': 'N1', 'hire_date': '2025-01-01', 'position': 'Clerk'}
        self.client.post(reverse('admin:accounts_staff_add'), profile)
        # A profile stays with its person. Its expenses would move along.
        other = CustomUser.objects.create_user('other@example.com', 'test-pass-1')
        self.client.post(reverse('admin:accounts_staff_change', args=[new.staff_profile.pk]), profile | {'user': other.pk, 'position': 'Lead'})
        new.staff_profile.refresh_from_db()
        self.assertEqual((new.staff_profile.user, new.staff_profile.position), (new, 'Lead'))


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
