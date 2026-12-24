from django import forms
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
        day = self.cleaned_data['date_incurred']
        if day.year < timezone.localdate().year - 5:
            raise forms.ValidationError('This date is more than five years ago. Check the year.')
        return day
