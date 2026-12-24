from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.paginator import Paginator
from django.db import transaction
from django.db.models import Count, Sum
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_POST

from .forms import ExpenseForm
from .models import Expenses, StaleExpense


def visible_to(user):
    """Approvers and payers see every expense. Everyone else sees their own."""
    expenses = Expenses.objects.select_related('staff__user', 'customer')
    if user.has_perm('accounts.can_approve_expense') or user.has_perm('accounts.can_reimburse_expense'):
        return expenses
    return expenses.filter(staff__user=user)


@login_required
def expense_list(request):
    everything = visible_to(request.user)
    totals = {row['status']: row for row in everything.order_by().values('status').annotate(count=Count('id'), sum=Sum('amount'))}
    tabs = [
        {'status': status, 'label': label, 'count': totals.get(status, {}).get('count', 0), 'sum': totals.get(status, {}).get('sum', 0)}
        for status, label in Expenses.STATUS_CHOICES
    ]
    status = request.GET.get('status', '')
    expenses = everything.filter(status=status) if status in dict(Expenses.STATUS_CHOICES) else everything
    return render(request, 'expense_list.html', {
        'page': Paginator(expenses, 25).get_page(request.GET.get('page')),
        'tabs': tabs,
        'status': status,
        'can_submit': hasattr(request.user, 'staff_profile'),
    })


@login_required
def expense_detail(request, expense_id):
    expense = get_object_or_404(visible_to(request.user), id=expense_id)
    reasons = {action: expense.why_not(request.user, action) for action in expense.ACTIONS}
    needed = [action for action, rule in expense.ACTIONS.items() if rule[0] == expense.status]
    return render(request, 'expense_detail.html', {
        'expense': expense,
        'events': expense.events.select_related('actor'),
        'allowed': [action for action in needed if not reasons[action]],
        # Say why only to people whose job this would be.
        'blocked': next((reasons[a] for a in needed if reasons[a] and request.user.has_perm(expense.ACTIONS[a][2])), ''),
    })


@login_required
@require_POST
def expense_act(request, expense_id, action):
    if action not in Expenses.ACTIONS:
        raise Http404
    expense = get_object_or_404(visible_to(request.user), id=expense_id)
    note = request.POST.get('note', '').strip()[:300]
    if action == 'reject' and not note:
        messages.error(request, 'Write a reason, so the person knows what to fix.')
        return redirect('expense_detail', expense_id)
    try:
        expense.act(request.user, action, note)
    except StaleExpense as error:
        messages.error(request, str(error))
    else:
        messages.success(request, f'{expense.get_status_display()}.')
    return redirect('expense_detail', expense_id)


@login_required
def expense_create(request):
    staff = getattr(request.user, 'staff_profile', None)
    if staff is None:
        messages.error(request, 'Your account has no staff profile yet. Ask an administrator to add one.')
        return redirect('expense_list')
    form = ExpenseForm(request.POST or None)
    if request.method == 'POST' and form.is_valid():
        with transaction.atomic():
            # A double click sends the same form twice. One claim is one payment.
            if staff.expenses.filter(**form.cleaned_data).exclude(status='rejected').exists():
                form.add_error(None, 'You already sent this one in. If it is a second one, say so in “What was it for?”.')
            else:
                form.instance.staff = staff
                expense = form.save()
                expense.events.create(actor=request.user, action='submit')
                messages.success(request, 'Sent for approval.')
                return redirect('expense_detail', expense.id)
    return render(request, 'expense_form.html', {'form': form})
