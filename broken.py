"""Temporary: breaks one rule at a time on PostgreSQL. Taken out again before the merge."""
import re, subprocess
from pathlib import Path
M, G, V = Path('accounts/models.py'), Path('accounts/migrations/0009_one_claim_per_receipt.py'), Path('accounts/views.py')
keep = {p: p.read_text('utf-8') for p in (M, G, V)}
def cut(text, start, end):
    i = text.index(start); return text[:i] + text[text.index(end, i):]
no_model = cut(keep[M], '        constraints = [\n            # A double click', '        permissions = [')
no_rule = {M: no_model, G: re.sub(r'operations = \[.*\n    \]', 'operations = []', keep[G], flags=re.S)}
old_view = keep[V].replace('        try:\n            with transaction.atomic():\n                expense = form.save()', "        try:\n            with transaction.atomic():\n                if staff.expenses.filter(**form.cleaned_data).exclude(status='rejected').exists():\n                    raise IntegrityError\n                expense = form.save()")
assert old_view != keep[V]
said = keep[V].replace("            form.full_clean()\n", "            form.add_error(None, 'You already sent this one in.')\n")
cases = {
    'as it is': {},
    'no rule at all': no_rule,
    'only the old look before saving': {**no_rule, V: old_view.replace("            form.full_clean()\n", "            form.add_error(None, 'You already sent this one in.')\n")},
    'the rule only in the model, not in the database': {G: no_rule[G]},
    'the refusal of the database is not caught': {V: keep[V].replace('except IntegrityError', 'except ZeroDivisionError')},
    'the whole text in the index': {p: keep[p].replace("MD5('description')", "'description'").replace("django.db.models.functions.text.MD5('description')", "models.F('description')").replace("django.db.models.functions.text.'description'", "models.F('description')") for p in (M, G)},
    'a rejected claim blocks too': {M: keep[M].replace("condition=~models.Q(status='rejected'), ", ''), G: keep[G].replace("condition=models.Q(('status', 'rejected'), _negated=True), ", '')},
}
for name, change in cases.items():
    for p, text in keep.items(): p.write_text(change.get(p, text), 'utf-8')
    out = subprocess.run(['python', 'manage.py', 'test'], capture_output=True, text=True); out = out.stdout + out.stderr
    print(f'## {name}:', 'PASSES' if '\nOK' in out else 'FAILS', '|', ' '.join(sorted(set(re.findall(r'^(?:FAIL|ERROR): (\w+)', out, re.M)))) or out[-300:] if '\nOK' not in out else '', flush=True)
for p, text in keep.items(): p.write_text(text, 'utf-8')
