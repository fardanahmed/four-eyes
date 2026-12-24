from django import forms
from django.core.exceptions import ValidationError
from django.utils import timezone

from .models import Expenses


class ExpenseForm(forms.ModelForm):
    class Meta:
        model = Expenses
        fields = ['amount', 'date_incurred', 'customer', 'description']
        labels = {
            'amount': 'Amount in dollars',
            'date_incurred': 'Date on the receipt',
            'customer': 'Customer, if it was for one',
            'description': 'What was it for?',
        }
        widgets = {
            'date_incurred': forms.DateInput(attrs={'type': 'date'}),
            'description': forms.Textarea(attrs={'rows': 3}),
        }

    def clean_date_incurred(self):
        date = self.cleaned_data['date_incurred']
        if date > timezone.localdate():
            raise ValidationError('This date is in the future.')
        return date
