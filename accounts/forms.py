from django import forms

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
