from datetime import date

from django.contrib.auth.models import Permission
from django.test import TestCase
from django.urls import reverse

from .models import CustomUser, Expenses, Staff


class ExpenseApprovalTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.employee = CustomUser.objects.create_user('employee@example.com', 'test-pass-1')
        cls.approver = CustomUser.objects.create_user('approver@example.com', 'test-pass-2')
        cls.approver.user_permissions.add(Permission.objects.get(codename='can_approve_expense'))
        staff = Staff.objects.create(
            user=cls.employee, employee_id='E1', hire_date=date(2025, 1, 1), position='Clerk'
        )
        cls.expense = Expenses.objects.create(
            staff=staff, amount='25.00', description='Taxi', date_incurred=date(2025, 2, 1)
        )
        cls.url = reverse('approve_expense', args=[cls.expense.id])

    def decide(self, action):
        response = self.client.post(self.url, {'action': action})
        self.expense.refresh_from_db()
        return response

    def test_login_uses_the_email_address(self):
        self.assertTrue(self.client.login(username='approver@example.com', password='test-pass-2'))
        self.assertFalse(self.client.login(username='approver@example.com', password='wrong'))

    def test_visitor_is_sent_to_login(self):
        self.assertRedirects(
            self.decide('approve'), f"{reverse('login')}?next={self.url}", fetch_redirect_response=False
        )
        self.assertEqual(self.expense.status, 'pending')

    def test_user_without_the_permission_gets_403(self):
        self.client.force_login(self.employee)
        self.assertEqual(self.decide('approve').status_code, 403)
        self.assertEqual(self.expense.status, 'pending')

    def test_approver_can_approve(self):
        self.client.force_login(self.approver)
        self.assertRedirects(self.decide('approve'), reverse('expense_list'))
        self.assertEqual(self.expense.status, 'approved')

    def test_approver_can_reject(self):
        self.client.force_login(self.approver)
        self.decide('reject')
        self.assertEqual(self.expense.status, 'rejected')

    def test_a_decision_is_final(self):
        self.client.force_login(self.approver)
        self.decide('reject')
        self.decide('approve')
        self.assertEqual(self.expense.status, 'rejected')
