from decimal import Decimal

from django.contrib.auth.models import AbstractBaseUser, PermissionsMixin, BaseUserManager
from django.core.exceptions import PermissionDenied, ValidationError
from django.core.validators import MinValueValidator
from django.db import models, transaction
from django.db.models.functions import Lower
from django.utils import timezone

class CustomUserManager(BaseUserManager):

    def get_by_natural_key(self, email):
        # Nobody thinks of Amir@ and amir@ as two addresses.
        return self.get(email__iexact=email)

    def create_user(self, email, password=None, **extra_fields):
        if not email:
            raise ValueError('The Email field must be set')
        email = self.normalize_email(email)
        user = self.model(email=email, **extra_fields)
        user.set_password(password)
        user.save(using=self._db)
        return user

    def create_superuser(self, email, password=None, **extra_fields):
        extra_fields.setdefault('is_staff', True)
        extra_fields.setdefault('is_superuser', True)
        extra_fields.setdefault('is_active', True)

        if extra_fields.get('is_staff') is not True:
            raise ValueError('Superuser must have is_staff=True.')
        if extra_fields.get('is_superuser') is not True:
            raise ValueError('Superuser must have is_superuser=True.')

        return self.create_user(email, password, **extra_fields)


class CustomUser(AbstractBaseUser, PermissionsMixin):

    email = models.EmailField(unique=True)
    first_name = models.CharField(max_length=30, blank=True)
    last_name = models.CharField(max_length=30, blank=True)
    is_staff = models.BooleanField(default=False)
    is_active = models.BooleanField(default=True)
    date_joined = models.DateTimeField(default=timezone.now)

    objects = CustomUserManager()

    USERNAME_FIELD = 'email'
    REQUIRED_FIELDS = []

    class Meta:
        constraints = [
            models.UniqueConstraint(Lower('email'), name='one_account_per_email', violation_error_message='There is an account with this email already.'),
        ]

    def get_full_name(self):
        return f'{self.first_name} {self.last_name}'.strip()

    def __str__(self):
        return self.email
    
class Staff(models.Model):
    user = models.OneToOneField(
        'CustomUser', 
        on_delete=models.CASCADE, 
        related_name='staff_profile'
    )
    employee_id = models.CharField(max_length=20, unique=True)
    phone_number = models.CharField(max_length=15, blank=True, null=True)
    hire_date = models.DateField()
    position = models.CharField(max_length=100)
    
    def __str__(self):
        return self.user.get_full_name() or f"{self.user.email} ({self.employee_id})"

class Customer(models.Model):
    name = models.CharField(max_length=100)
    email = models.EmailField(unique=True)
    phone_number = models.CharField(max_length=15, blank=True, null=True)
    address = models.TextField(blank=True, null=True)
    created_date = models.DateTimeField(auto_now_add=True)
    
    def __str__(self):
        return self.name

class StaleExpense(Exception):
    """Somebody else acted on this expense first."""


def not_in_the_future(day):
    if day > timezone.localdate():
        raise ValidationError('This date is in the future.')


def not_years_ago(day):
    if day.year < timezone.localdate().year - 5:
        raise ValidationError('This date is more than five years ago. Check the year.')


class Expenses(models.Model):
    STATUS_CHOICES = [
        ('pending', 'Pending'),
        ('approved', 'Approved'),
        ('rejected', 'Rejected'),
        ('reimbursed', 'Reimbursed'),
    ]
    
    # PROTECT: removing a person or a customer must not change what was claimed.
    staff = models.ForeignKey(
        'Staff', 
        on_delete=models.PROTECT, 
        related_name='expenses'
    )
    customer = models.ForeignKey(
        'Customer', 
        on_delete=models.PROTECT, 
        related_name='customer_expenses', 
        blank=True, 
        null=True
    )
    amount = models.DecimalField(max_digits=10, decimal_places=2, validators=[MinValueValidator(Decimal('0.01'))])
    description = models.TextField()
    date_incurred = models.DateField(db_index=True, validators=[not_in_the_future, not_years_ago])
    status = models.CharField(
        max_length=10, 
        choices=STATUS_CHOICES, 
        default='pending',
        db_index=True
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    
    class Meta:
        verbose_name = 'Expense'
        verbose_name_plural = 'Expenses'
        ordering = ['-date_incurred', '-created_at']
        indexes = [
            models.Index(fields=['status', 'date_incurred']),
            models.Index(fields=['staff', 'status']),
        ]
        permissions = [
            ("can_approve_expense", "Can approve expense"),
            ("can_reimburse_expense", "Can reimburse expense"),
        ]
    
    # action: (status it needs, status it gives, permission it needs)
    ACTIONS = {
        'approve': ('pending', 'approved', 'accounts.can_approve_expense'),
        'reject': ('pending', 'rejected', 'accounts.can_approve_expense'),
        'reimburse': ('approved', 'reimbursed', 'accounts.can_reimburse_expense'),
    }

    def why_not(self, user, action):
        """The reason this user may not do this, or an empty string. Superusers follow the same rules."""
        needs, _, permission = self.ACTIONS[action]
        if self.status != needs:
            return f'This expense is {self.get_status_display().lower()}.'
        if not user.has_perm(permission):
            return 'You do not have the permission for this.'
        if self.staff.user_id == user.pk:
            return 'This is your own expense. Someone else has to decide.'
        did = self.events.filter(actor=user).values_list('action', flat=True)
        if action == 'reimburse' and 'approve' in did:
            return 'You approved this expense. Someone else has to pay it.'
        if action != 'reimburse' and 'submit' in did:
            return 'You entered this expense. Someone else has to decide.'
        return ''

    def act(self, user, action, note=''):
        reason = self.why_not(user, action)
        if reason:
            raise (StaleExpense if self.status != self.ACTIONS[action][0] else PermissionDenied)(reason)
        needs, gives, _ = self.ACTIONS[action]
        with transaction.atomic():
            # The filter on status decides who wins when two people press a button at once.
            if not Expenses.objects.filter(pk=self.pk, status=needs).update(status=gives, updated_at=timezone.now()):
                raise StaleExpense('Someone else just decided on this expense.')
            self.events.create(actor=user, action=action, note=note)
        self.refresh_from_db()

    def __str__(self):
        return f"Expense of ${self.amount} by {self.staff} on {self.date_incurred}"


class ExpenseEvent(models.Model):
    """One line of an expense's history. Lines are added, never changed."""
    ACTION_CHOICES = [
        ('submit', 'Submitted'),
        ('approve', 'Approved'),
        ('reject', 'Rejected'),
        ('reimburse', 'Reimbursed'),
    ]

    expense = models.ForeignKey(Expenses, on_delete=models.CASCADE, related_name='events')
    actor = models.ForeignKey(CustomUser, on_delete=models.PROTECT, related_name='+')
    action = models.CharField(max_length=10, choices=ACTION_CHOICES)
    note = models.CharField(max_length=300, blank=True)
    at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['at', 'id']

    def __str__(self):
        return f'{self.get_action_display()} by {self.actor}'
