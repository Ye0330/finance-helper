"""Read-only forecasting controls for the Finance Helper Prediction tab."""

from datetime import date
from math import isfinite
from pathlib import Path
from textwrap import shorten
import tkinter as tk
from tkinter import messagebox, ttk

from forecast import (TARGET_BUCKETS, BucketAssumptions, ForecastAssumptions,
                      forecast, review_history)


BUCKET_LABELS = {'Living': 'Living', 'Self-Inv': 'Self-improvement'}
HORIZONS = {'Next month': 1, 'Next 3 months': 3}


def _money(value):
    return f'-${abs(value):,.2f}' if value < 0 else f'${value:,.2f}'


def _range(values):
    return f"{_money(values['low'])} to {_money(values['high'])}"


class _ScrollPage(ttk.Frame):
    """A page whose content remains usable in a narrow or short notebook."""

    def __init__(self, parent):
        super().__init__(parent)
        self.columnconfigure(0, weight=1)
        self.rowconfigure(0, weight=1)
        self.canvas = tk.Canvas(self, highlightthickness=0, background='#eff3f8', width=1, height=1)
        self.canvas.grid(row=0, column=0, sticky='nsew')
        scrollbar = ttk.Scrollbar(self, orient='vertical', command=self.canvas.yview)
        scrollbar.grid(row=0, column=1, sticky='ns')
        self.canvas.configure(yscrollcommand=scrollbar.set)
        self.content = ttk.Frame(self.canvas, padding=(6, 8, 12, 12))
        self.window = self.canvas.create_window(0, 0, window=self.content, anchor='nw')
        self.content.bind('<Configure>', self._update_region)
        self.canvas.bind('<Configure>', self._resize)
        self.wrap_labels = []

    def _update_region(self, _event=None):
        self.canvas.configure(scrollregion=self.canvas.bbox('all'))

    def _resize(self, event):
        self.canvas.itemconfigure(self.window, width=max(1, event.width))
        for label, inset in self.wrap_labels:
            label.configure(wraplength=max(180, event.width - inset))

    def wrap(self, label, inset=38):
        self.wrap_labels.append((label, inset))
        return label

    def bind_scrolling(self):
        def wheel(event):
            if self.canvas.yview() != (0.0, 1.0):
                self.canvas.yview_scroll(-1 if event.delta > 0 else 1, 'units')
            return 'break'

        def visit(widget):
            widget.bind('<MouseWheel>', wheel, add='+')
            for child in widget.winfo_children():
                visit(child)

        visit(self.content)
        self.canvas.bind('<MouseWheel>', wheel)


class PredictionPanel(ttk.Frame):
    """Forecast a ledger without changing its transactions or its saved policy.

    Call ``set_ledger`` after loading or changing a ledger, and ``activate`` when
    this tab is selected. Reporting-period filters deliberately do not apply.
    All editable assumptions and history overrides live only in this panel.
    """

    def __init__(self, parent):
        super().__init__(parent, padding=10)
        self.ledger = None
        self.result = None
        self._ledger_key = None
        self._first_prediction_pending = True
        self._muting = True
        self._busy = False
        self._history_dirty = True
        self._review = []
        self._history_ids = {}
        self.included_ids = set()
        self.excluded_ids = set()
        self.excluded_months = set()
        self.as_of_var = tk.StringVar(value=date.today().isoformat())
        self.horizon_var = tk.StringVar(value='Next month')
        self.history_months_var = tk.StringVar(value='6')
        self.income_pct_var = tk.StringVar(value='0')
        self.monthly_income_var = tk.StringVar()
        self.extra_split_income_var = tk.StringVar(value='0')
        self.bucket_vars = {
            bucket: {key: tk.StringVar(value='' if key in ('monthly_spending', 'opening_balance') else '0')
                     for key in ('spending_pct', 'monthly_spending', 'extra_income',
                                 'extra_spending', 'reserve', 'opening_balance')}
            for bucket in TARGET_BUCKETS
        }
        self.bucket_entries = {bucket: {} for bucket in TARGET_BUCKETS}
        self.status_var = tk.StringVar(value='Load a ledger to calculate a forecast.')
        self.target_var = tk.StringVar(value='Next calendar month')
        self.summary_vars = {key: tk.StringVar(value='—') for key in ('income', 'spending', 'available')}
        self.balance_range_var = tk.StringVar()
        self.opening_var = tk.StringVar(value='Projected starting balance: —')
        self.advanced_visible = False
        self.details_var = tk.StringVar()
        self.warnings_var = tk.StringVar()
        self.diagnostics_var = tk.StringVar()
        self.history_detail_var = tk.StringVar(value='Select a transaction to review its description and automatic decision.')
        self.history_status_var = tk.StringVar()
        self._build()
        for variable in self._input_variables():
            variable.trace_add('write', self._on_input_changed)
        self.horizon_var.trace_add('write', self._on_horizon_changed)
        self._muting = False
        self._update_input_states()

    def _build(self):
        self.columnconfigure(0, weight=1)
        self.rowconfigure(2, weight=1)
        controls = ttk.Frame(self)
        controls.grid(row=0, column=0, sticky='ew')
        for column, label in enumerate(HORIZONS):
            ttk.Radiobutton(controls, text=label, variable=self.horizon_var, value=label).grid(
                row=0, column=column, sticky='w', padx=(0, 16))
        controls.columnconfigure(2, weight=1)
        self.predict_button = ttk.Button(controls, text='Refresh', command=self.predict, state='disabled')
        self.predict_button.grid(row=0, column=3, sticky='e')
        target_label = ttk.Label(self, textvariable=self.target_var, style='Muted.TLabel', wraplength=600)
        target_label.grid(row=1, column=0, sticky='w', pady=(6, 8))
        self.summary_frame = ttk.Frame(self)
        self.summary_frame.grid(row=2, column=0, sticky='nsew')
        self._build_summary()
        self.status_label = ttk.Label(self, textvariable=self.status_var, wraplength=600, style='Muted.TLabel')
        self.status_label.grid(row=3, column=0, sticky='ew', pady=(6, 4))
        self.advanced_button = ttk.Button(self, text='Assumptions & details', command=self.toggle_advanced)
        self.advanced_button.grid(row=4, column=0, sticky='w')
        self.pages = ttk.Notebook(self)
        self.pages.grid(row=2, column=0, sticky='nsew')
        self.pages.grid_remove()
        self.results_page = _ScrollPage(self.pages)
        self.assumptions_page = _ScrollPage(self.pages)
        self.history_page = ttk.Frame(self.pages, padding=8)
        self.pages.add(self.assumptions_page, text='Assumptions')
        self.pages.add(self.history_page, text='History review')
        self.pages.add(self.results_page, text='Model details')
        self.pages.bind('<<NotebookTabChanged>>', self._on_page_selected)
        self._build_results()
        self._build_assumptions()
        self._build_history()
        self.bind('<Configure>', lambda event: self._resize_labels(event, target_label))

    def _resize_labels(self, event, target_label):
        if event.widget is self:
            width = max(250, event.width - 24)
            target_label.configure(wraplength=width)
            self.status_label.configure(wraplength=width)
            self.history_detail_label.configure(wraplength=max(230, width - 32))
            self.scope_label.configure(wraplength=width)
            for label in self.card_labels:
                label.configure(wraplength=max(120, (width - 48) // 3))

    def _build_summary(self):
        host = self.summary_frame
        cards = ttk.Frame(host)
        cards.pack(fill='x')
        self.card_labels = []
        for column, (key, title) in enumerate((('income', 'Expected income'),
                                             ('spending', 'Expected spending'),
                                             ('available', 'Expected balance'))):
            cards.columnconfigure(column, weight=1, uniform='prediction-card')
            card = ttk.Frame(cards, padding=(10, 8), style='Card.TFrame')
            card.grid(row=0, column=column, sticky='nsew', padx=(0, 6) if column < 2 else 0)
            title_label = ttk.Label(card, text=title, style='Card.TLabel', wraplength=170)
            title_label.pack(anchor='w')
            value = ttk.Label(card, textvariable=self.summary_vars[key], style='Value.TLabel',
                              font=('Segoe UI', 15, 'bold'))
            value.pack(anchor='w', pady=(5, 0))
            self.card_labels.append(title_label)
            if key == 'available':
                self.balance_value_label = value
                ranges = ttk.Label(card, textvariable=self.balance_range_var, style='Card.TLabel',
                                   font=('Segoe UI', 8), wraplength=170)
                ranges.pack(anchor='w', pady=(4, 0))
                self.card_labels.append(ranges)
        ttk.Label(host, textvariable=self.opening_var, style='Muted.TLabel').pack(
            anchor='w', pady=(9, 7))
        frame = ttk.Frame(host)
        frame.pack(fill='x')
        self.result_tree = ttk.Treeview(frame, columns=('bucket', 'income', 'spending', 'balance'),
                                       show='headings', height=2, selectmode='none')
        for key, title, width in [('bucket', 'Budget bucket', 155), ('income', 'Income', 105),
                                  ('spending', 'Spending', 105), ('balance', 'Ending balance', 125)]:
            self.result_tree.heading(key, text=title)
            self.result_tree.column(key, width=width, minwidth=90 if key == 'bucket' else 75,
                                    anchor='w' if key == 'bucket' else 'e')
        self.result_tree.pack(fill='x')
        self.result_tree.tag_configure('shortfall', foreground='#b94a48')
        self.scope_label = ttk.Label(host, text='Living + Self-improvement only. Income is their allocated share; '
                                    'ending balance includes existing funds.', style='Muted.TLabel',
                                    wraplength=600, justify='left')
        self.scope_label.pack(fill='x', pady=(8, 0))

    def toggle_advanced(self):
        self.advanced_visible = not self.advanced_visible
        if self.advanced_visible:
            self.summary_frame.grid_remove()
            self.pages.grid()
            self.advanced_button.configure(text='Back to forecast')
        else:
            self.pages.grid_remove()
            self.summary_frame.grid()
            self.advanced_button.configure(text='Assumptions & details')

    def _build_results(self):
        page = self.results_page
        host = page.content
        intro = ttk.Label(host, text='Ending balance: P10–P90 is a simulated range, '
                          'not a calibrated 80% guarantee. Actual outcomes can fall outside it.',
                          style='Muted.TLabel', wraplength=570, justify='left')
        page.wrap(intro).pack(fill='x', pady=(0, 10))
        explanation = ttk.Label(host,
            text='Conservative buffer = P10 ending balance minus your minimum reserve. A negative value is a projected '
                 'shortfall. This is capacity at the end of the forecast period, not money available today. Below reserve is the share '
                 'of simulations ending below your reserve, not a guaranteed probability.',
            style='Muted.TLabel', wraplength=570, justify='left')
        page.wrap(explanation).pack(fill='x', pady=10)
        detail = ttk.Label(host, textvariable=self.details_var, wraplength=570, justify='left')
        page.wrap(detail).pack(fill='x', pady=(4, 8))
        warnings = ttk.Label(host, textvariable=self.warnings_var, foreground='#986318', wraplength=570, justify='left')
        page.wrap(warnings).pack(fill='x', pady=(2, 8))
        diagnostics = ttk.Label(host, textvariable=self.diagnostics_var, style='Muted.TLabel',
                                wraplength=570, justify='left')
        page.wrap(diagnostics).pack(fill='x', pady=(2, 8))
        page.bind_scrolling()

    def _build_assumptions(self):
        page = self.assumptions_page
        host = page.content
        window = ttk.LabelFrame(host, text='Forecast data', padding=10)
        window.pack(fill='x', pady=(0, 10))
        window.columnconfigure(1, weight=1)
        ttk.Label(window, text='As of').grid(row=0, column=0, sticky='w', padx=(0, 10))
        self.as_of_entry = ttk.Entry(window, textvariable=self.as_of_var, width=12)
        self.as_of_entry.grid(row=0, column=1, sticky='e', pady=5)
        self.as_of_entry.bind('<Return>', lambda _event: self.predict())
        ttk.Label(window, text='History (completed months)').grid(row=1, column=0, sticky='w', padx=(0, 10))
        ttk.Combobox(window, textvariable=self.history_months_var, values=('3', '6', '12'),
                     state='readonly', width=10).grid(row=1, column=1, sticky='e', pady=5)
        info = ttk.Label(host, text='Monthly overrides repeat for each forecast month. Extras apply once to the '
                         'whole selected period. The rest of the '
                         'current month uses the historical baseline to project the opening balance. '
                         'Use an opening-balance override if you have a confirmed next-month starting balance.',
                         style='Muted.TLabel', wraplength=570, justify='left')
        page.wrap(info).pack(fill='x', pady=(0, 10))
        income = ttk.LabelFrame(host, text='Ordinary income', padding=10)
        income.pack(fill='x', pady=(0, 10))
        income.columnconfigure(0, weight=1)
        self.income_pct_entry = self._field(income, 0, 'Historical income adjustment (%)', self.income_pct_var)
        self.monthly_income_entry = self._field(income, 1, 'Monthly income override ($)', self.monthly_income_var)
        self._field(income, 2, 'Extra income to split · once per period ($)', self.extra_split_income_var)
        hint = ttk.Label(income, text='Blank override uses history, preserving direct income assignments. '
                         'An override replaces the percentage adjustment and uses the current ratios; extra split '
                         'income also uses the ratios. Received interest and scholarships are excluded from the historical forecast baseline; Government income is included.',
                         style='Muted.TLabel', wraplength=540, justify='left')
        page.wrap(hint, 62).grid(row=3, column=0, columnspan=2, sticky='ew', pady=(7, 0))
        labels = [
            ('spending_pct', 'Historical spending adjustment (%)'),
            ('monthly_spending', 'Monthly spending override ($)'),
            ('extra_income', 'Extra income · once per period ($)'),
            ('extra_spending', 'Extra spending · once per period ($)'),
            ('reserve', 'Minimum closing reserve ($)'),
            ('opening_balance', 'Starting balance override ($)'),
        ]
        for bucket in TARGET_BUCKETS:
            frame = ttk.LabelFrame(host, text=BUCKET_LABELS[bucket], padding=10)
            frame.pack(fill='x', pady=(0, 10))
            frame.columnconfigure(0, weight=1)
            for row, (key, label) in enumerate(labels):
                self.bucket_entries[bucket][key] = self._field(frame, row, label, self.bucket_vars[bucket][key])
            hint = ttk.Label(frame, text='Blank spending override uses history. Blank opening override uses the '
                             'projected balance at next month’s start; enter 0 explicitly for a zero balance.',
                             style='Muted.TLabel', wraplength=540, justify='left')
            page.wrap(hint, 62).grid(row=len(labels), column=0, columnspan=2, sticky='ew', pady=(7, 0))
        ttk.Button(host, text='Reset assumptions and history overrides', command=self.reset_assumptions).pack(anchor='w', pady=4)
        page.bind_scrolling()

    @staticmethod
    def _field(parent, row, label, variable):
        ttk.Label(parent, text=label, wraplength=350).grid(row=row, column=0, sticky='w', pady=5, padx=(0, 8))
        entry = ttk.Entry(parent, textvariable=variable, width=16)
        entry.grid(row=row, column=1, sticky='e', pady=5)
        return entry

    @staticmethod
    def _tree(parent, columns, height, expand=True):
        frame = ttk.Frame(parent)
        frame.pack(fill='both' if expand else 'x', expand=expand)
        frame.columnconfigure(0, weight=1)
        frame.rowconfigure(0, weight=1)
        tree = ttk.Treeview(frame, columns=[key for key, _, _ in columns], show='headings', height=height,
                            selectmode='extended')
        for key, label, width in columns:
            tree.heading(key, text=label)
            tree.column(key, width=width, minwidth=min(width, 80),
                        anchor='e' if key in ('amount', 'median', 'surplus', 'risk') else 'w')
        tree.grid(row=0, column=0, sticky='nsew')
        scrollbar = ttk.Scrollbar(frame, orient='vertical', command=tree.yview)
        scrollbar.grid(row=0, column=1, sticky='ns')
        horizontal = ttk.Scrollbar(frame, orient='horizontal', command=tree.xview)
        horizontal.grid(row=1, column=0, sticky='ew')
        tree.configure(yscrollcommand=scrollbar.set, xscrollcommand=horizontal.set)
        return tree

    def _build_history(self):
        host = self.history_page
        self.history_detail_label = ttk.Label(host, textvariable=self.history_detail_var, style='Muted.TLabel',
                                             wraplength=570, justify='left')
        self.history_detail_label.pack(side='bottom', fill='x', pady=(7, 0))
        ttk.Label(host, textvariable=self.history_status_var, style='Muted.TLabel', wraplength=570).pack(
            side='bottom', fill='x', pady=(5, 0))
        actions = ttk.Frame(host)
        actions.pack(side='bottom', fill='x', pady=(6, 0))
        self.history_buttons = []
        for label, mode in [('Include selected', 'include'), ('Exclude selected', 'exclude'), ('Use automatic', 'auto')]:
            button = ttk.Button(actions, text=label, command=lambda value=mode: self.set_history_override(value))
            button.pack(side='left', padx=(0, 5))
            self.history_buttons.append(button)
        month_box = ttk.LabelFrame(host, text='Training months · Omit missing or unrepresentative months', padding=7)
        month_box.pack(fill='x', pady=(0, 8))
        month_actions = ttk.Frame(month_box)
        month_actions.pack(side='right', fill='y', padx=(8, 0))
        ttk.Button(month_actions, text='Exclude month', command=lambda: self.set_month_override(True)).pack(fill='x', pady=2)
        ttk.Button(month_actions, text='Use automatic', command=lambda: self.set_month_override(False)).pack(fill='x', pady=2)
        self.month_tree = self._tree(month_box, [('month', 'Month', 115), ('status', 'Training use', 140)], height=3, expand=False)
        self.history_tree = self._tree(host, [
            ('date', 'Date', 90), ('bucket', 'Bucket', 120), ('amount', 'Amount', 88),
            ('use', 'Use', 92), ('reason', 'Reason', 225)], height=6)
        self.history_tree.bind('<<TreeviewSelect>>', self._show_history_detail)

    def _input_variables(self):
        return [self.as_of_var, self.history_months_var, self.income_pct_var,
                self.monthly_income_var, self.extra_split_income_var,
                *(variable for variables in self.bucket_vars.values() for variable in variables.values())]

    def _update_input_states(self):
        self.income_pct_entry.configure(state='disabled' if self.monthly_income_var.get().strip() else 'normal')
        for bucket in TARGET_BUCKETS:
            self.bucket_entries[bucket]['spending_pct'].configure(
                state='disabled' if self.bucket_vars[bucket]['monthly_spending'].get().strip() else 'normal')

    def _on_input_changed(self, *_args):
        if self._muting:
            return
        self._update_input_states()
        self._history_dirty = True
        self._invalidate('Assumptions changed. Click Refresh to update the forecast.')
        if self.pages.select() == str(self.history_page):
            self._refresh_history()

    def _on_horizon_changed(self, *_args):
        if self._muting:
            return
        self._invalidate('Updating the forecast period…')
        if self.ledger is not None:
            self.predict(show_errors=False)

    def _invalidate(self, message):
        self.result = None
        self._clear_tree(self.result_tree)
        for variable in self.summary_vars.values():
            variable.set('—')
        self.balance_range_var.set('')
        self.opening_var.set('Projected starting balance: —')
        self.details_var.set('')
        self.warnings_var.set('')
        self.diagnostics_var.set('')
        self.status_var.set(message if self.ledger is not None else 'Load a ledger to calculate a forecast.')
        self.target_var.set('Next 3 calendar months' if self.horizon_var.get() == 'Next 3 months' else 'Next calendar month')

    @staticmethod
    def _clear_tree(tree):
        children = tree.get_children()
        if children:
            tree.delete(*children)

    @staticmethod
    def _key_for_ledger(ledger):
        if ledger is None:
            return None
        path = getattr(getattr(ledger, 'storage', None), 'path', None)
        return ('path', str(Path(path).expanduser().resolve()).casefold()) if path else ('object', id(ledger))

    def set_ledger(self, ledger):
        key = self._key_for_ledger(ledger)
        changed = key != self._ledger_key
        self.ledger = ledger
        self._ledger_key = key
        if changed:
            self.reset_assumptions()
        self._first_prediction_pending = True
        self._history_dirty = True
        self._invalidate('Ledger updated. Click Refresh to update the forecast.')
        self.predict_button.configure(state='normal' if ledger is not None else 'disabled')
        if self.pages.select() == str(self.history_page):
            self._refresh_history()

    def activate(self):
        """Automatically predict the first time this ledger's tab is activated."""
        if self.ledger is not None and self._first_prediction_pending:
            self._first_prediction_pending = False
            return self.predict(show_errors=False)
        return self.result is not None

    def reset_assumptions(self):
        self._muting = True
        try:
            self.as_of_var.set(date.today().isoformat())
            self.horizon_var.set('Next month')
            self.history_months_var.set('6')
            self.income_pct_var.set('0')
            self.monthly_income_var.set('')
            self.extra_split_income_var.set('0')
            for variables in self.bucket_vars.values():
                for key, variable in variables.items():
                    variable.set('' if key in ('monthly_spending', 'opening_balance') else '0')
            self.included_ids.clear()
            self.excluded_ids.clear()
            self.excluded_months.clear()
        finally:
            self._muting = False
        self._update_input_states()
        self._history_dirty = True
        self._review = []
        self._history_ids.clear()
        self._clear_tree(self.history_tree)
        self._clear_tree(self.month_tree)
        self.history_detail_var.set('Select a transaction to review its description and automatic decision.')
        self._invalidate('Assumptions reset. Click Refresh to update the forecast.')
        if self.advanced_visible:
            self.toggle_advanced()
        if self.pages.select() == str(self.history_page):
            self._refresh_history()

    def _read_window(self):
        text = self.as_of_var.get().strip()
        try:
            as_of = date.fromisoformat(text)
            if as_of.isoformat() != text:
                raise ValueError
        except ValueError:
            raise ValueError('As of must be a valid date in YYYY-MM-DD format.') from None
        try:
            months = int(self.history_months_var.get())
        except ValueError:
            raise ValueError('Choose 3, 6 or 12 history months.') from None
        if months not in (3, 6, 12):
            raise ValueError('Choose 3, 6 or 12 history months.')
        return as_of, months

    @staticmethod
    def _read_number(variable, label, *, optional=False, negative=False):
        value = variable.get().strip()
        if not value and optional:
            return None
        try:
            result = float(value)
            if not isfinite(result):
                raise ValueError
        except ValueError:
            raise ValueError(f'{label} must be a valid number' + (' or blank.' if optional else '.')) from None
        if result < 0 and not negative:
            raise ValueError(f'{label} must be zero or greater.')
        return result

    def _read_assumptions(self):
        as_of, months = self._read_window()
        horizon = HORIZONS.get(self.horizon_var.get())
        if horizon is None:
            raise ValueError('Choose Next month or Next 3 months.')
        monthly_income = self._read_number(self.monthly_income_var, 'Monthly income override', optional=True)
        income_pct = (0 if monthly_income is not None else
                      self._read_number(self.income_pct_var, 'Income adjustment', negative=True))
        if income_pct < -100:
            raise ValueError('Income adjustment cannot be less than -100%.')
        buckets = {}
        for bucket, variables in self.bucket_vars.items():
            label = BUCKET_LABELS[bucket]
            monthly_spending = self._read_number(variables['monthly_spending'], f'{label} spending override', optional=True)
            spending_pct = (0 if monthly_spending is not None else
                            self._read_number(variables['spending_pct'], f'{label} spending adjustment', negative=True))
            if spending_pct < -100:
                raise ValueError(f'{label} spending adjustment cannot be less than -100%.')
            buckets[bucket] = BucketAssumptions(
                spending_pct=spending_pct, monthly_spending=monthly_spending,
                extra_income=self._read_number(variables['extra_income'], f'{label} extra income'),
                extra_spending=self._read_number(variables['extra_spending'], f'{label} extra spending'),
                reserve=self._read_number(variables['reserve'], f'{label} reserve'),
                opening_balance=self._read_number(variables['opening_balance'], f'{label} opening override',
                                                  optional=True, negative=True))
        return ForecastAssumptions(as_of=as_of, history_months=months, horizon_months=horizon, income_pct=income_pct,
            monthly_income=monthly_income,
            extra_split_income=self._read_number(self.extra_split_income_var, 'Extra income to split'),
            buckets=buckets, included_ids=frozenset(self.included_ids), excluded_ids=frozenset(self.excluded_ids),
            excluded_months=frozenset(self.excluded_months))

    def predict(self, show_errors=True):
        """Validate the current scenario and replace results only after success."""
        if self.ledger is None or self._busy:
            return False
        self._invalidate('Calculating the forecast…')
        self._busy = True
        self.predict_button.configure(state='disabled')
        self.update_idletasks()
        try:
            assumptions = self._read_assumptions()
            result = forecast(list(self.ledger.transactions), dict(self.ledger.policy.ratios), assumptions)
            self._display_result(result)
        except Exception as exc:
            self._invalidate(f'Forecast unavailable: {exc}')
            if show_errors:
                messagebox.showerror('Could not predict', str(exc), parent=self.winfo_toplevel())
            return False
        finally:
            self._busy = False
            self.predict_button.configure(state='normal' if self.ledger is not None else 'disabled')
        self.result = result
        self._first_prediction_pending = False
        self._history_dirty = True
        if self.pages.select() == str(self.history_page):
            self._refresh_history()
        self.status_var.set('Forecast updated. Ranges are estimates; assumptions and model details are available below.')
        return True

    def _display_result(self, result):
        self._clear_tree(self.result_tree)
        self.target_var.set(f"{result['target_start']:%d %b %Y} – {result['target_end']:%d %b %Y} "
                            f"· As of {result['as_of']:%d %b}")
        summary = result['summary']
        for key, variable in self.summary_vars.items():
            variable.set(_money(summary[key]['expected']))
        self.balance_value_label.configure(foreground='#b94a48' if summary['available']['expected'] < 0 else '#087e8b')
        self.balance_range_var.set(f"P10–P90: {_range(summary['available'])}")
        self.opening_var.set(f"Projected starting balance: {_money(summary['opening']['expected'])}")
        details = [
            f"Expected balance = projected starting balance + income − spending.\n"
            f"{_money(summary['available']['expected'])} = {_money(summary['opening']['expected'])} + "
            f"{_money(summary['income']['expected'])} − {_money(summary['spending']['expected'])}.\n"
            f"Expected values are simulation means. Income on the main view includes only allocations to "
            f"Living and Self-improvement, using the existing four-bucket ratios and any direct assignments.",
            f"Whole-period ordinary income before allocation P10–P90: {_range(result['income'])} "
            f"(median {_money(result['income']['median'])}). Includes scenario extras; the historical baseline excludes received interest and scholarships."
        ]
        for row in result['rows']:
            bucket = row['bucket']
            if bucket not in TARGET_BUCKETS:
                continue
            self.result_tree.insert('', 'end', iid=bucket, values=(
                BUCKET_LABELS[bucket], _money(row['expected_income']), _money(row['expected_spending']),
                _money(row['expected_available'])),
                tags=('shortfall',) if row['expected_available'] < 0 else ())
            fixed = _money(row['fixed_spending']) if row['fixed_spending'] is not None else 'Overridden'
            details.append(
                f"{BUCKET_LABELS[bucket]}\n"
                f"Recorded balance as of {result['as_of']:%Y-%m-%d}: {_money(row['current_available'])}. "
                f"Projected starting balance P10–P90: {_range(row['opening'])} "
                f"(median {_money(row['opening']['median'])}).\n"
                f"Period spending P10–P90: {_range(row['spending'])} "
                f"(median {_money(row['spending']['median'])}); "
                f"identified fixed spending: {fixed} per month.\n"
                f"Ending balance P10–P90: {_range(row['available'])}; conservative buffer: "
                f"{_money(row['conservative_surplus'])}; simulations below reserve: {row['shortfall_risk']:.1%}.")
        self.details_var.set('\n\n'.join(details))
        self.warnings_var.set('\n'.join(f'• {warning}' for warning in result.get('warnings', [])))
        diagnostics = result.get('diagnostics', {})
        months = ', '.join(result.get('months', [])) or 'No complete usable months'
        text = f"Training months: {months}.\n{result.get('method', '')}"
        count = diagnostics.get('validation_count', 0)
        if count:
            text += f'\nHistorical validation: {count} held-out month(s).'
            text += ' Errors measure combined Living and Self-improvement baseline spending, before scenario adjustments.'
            for key, label in [('weighted_mae', 'Forecast mean absolute error'),
                               ('last_month_mae', 'Last-month baseline error'), ('mean_mae', 'Mean baseline error')]:
                value = diagnostics.get(key)
                if isinstance(value, (int, float)) and isfinite(value):
                    text += f' {label}: {_money(value)}.'
        else:
            text += '\nToo little history for a historical validation comparison.'
        fixed = diagnostics.get('fixed_components', [])
        if fixed:
            text += '\nIdentified recurring items:\n' + '\n'.join(
                f"• {item.get('description') or 'No description'}: {_money(item['monthly_amount'])}/month "
                f"({item.get('flow', '')}, {BUCKET_LABELS.get(item.get('bucket'), item.get('bucket') or 'Ratio income')})"
                for item in fixed)
        self.diagnostics_var.set(text.strip())

    def _on_page_selected(self, _event=None):
        if self.pages.select() == str(self.history_page) and self._history_dirty:
            self._refresh_history()

    @staticmethod
    def _month_choices(as_of, count):
        current = as_of.year * 12 + as_of.month - 1
        result = []
        for number in range(current - count, current):
            year, month = divmod(number, 12)
            if year >= 1:
                result.append(f'{year:04d}-{month + 1:02d}')
        return result

    def _refresh_history(self):
        self._clear_tree(self.history_tree)
        self._clear_tree(self.month_tree)
        self._history_ids.clear()
        self._review = []
        self.history_detail_var.set('Select a transaction to review its description and automatic decision.')
        if self.ledger is None:
            self.history_status_var.set('Load a ledger to review forecast training data.')
            return
        try:
            as_of, months = self._read_window()
            review = review_history(list(self.ledger.transactions), as_of, months)
        except (ValueError, TypeError) as exc:
            self.history_status_var.set(str(exc))
            return
        for month in self._month_choices(as_of, months):
            self.month_tree.insert('', 'end', iid=month, values=(month, 'Excluded' if month in self.excluded_months else 'Automatic'))
        self._review = review
        for index, record in enumerate(review):
            iid = f'transaction-{index}'
            self._history_ids[iid] = record['id']
            use, reason = self._review_decision(record)
            self.history_tree.insert('', 'end', iid=iid, values=(
                str(record['date'])[:10], BUCKET_LABELS.get(record.get('bucket'), record.get('bucket') or 'Ratio income'),
                _money(record['amount']), use, reason))
        self.history_status_var.set(f'{len(review)} history records. Overrides affect prediction only; recorded balances and the ledger stay unchanged.')
        self._history_dirty = False

    def _review_decision(self, record):
        txn_id = record['id']
        if str(record['date'])[:7] in self.excluded_months:
            return 'Excluded', 'Month excluded from training'
        if not record.get('editable', True):
            return 'Excluded', record['reason']
        if txn_id in self.excluded_ids:
            return 'Excluded', 'Your forecast override'
        if txn_id in self.included_ids:
            return 'Included', 'Your forecast override'
        return ('Auto: yes' if record['default_include'] else 'Auto: no'), record['reason']

    def _show_history_detail(self, _event=None):
        selected = self.history_tree.selection()
        if not selected:
            return
        first = selected[0]
        if first not in self._history_ids:
            return
        selected_ids = {self._history_ids[iid] for iid in selected if iid in self._history_ids}
        can_include = any(row.get('editable', True) for row in self._review if row['id'] in selected_ids)
        self.history_buttons[0].configure(state='normal' if can_include else 'disabled')
        record = next((row for row in self._review if row['id'] == self._history_ids[first]), None)
        if record:
            automatic = 'included' if record['default_include'] else 'excluded'
            description = shorten(str(record.get('description') or 'No description'), width=180, placeholder='…')
            reason = shorten(str(record['reason']), width=180, placeholder='…')
            self.history_detail_var.set(
                f"ID {record['id']} · {record.get('flow', '')} · {description}\n"
                f"Automatic: {automatic}. {reason}")

    def set_history_override(self, mode):
        if mode not in ('include', 'exclude', 'auto'):
            raise ValueError('Choose include, exclude or auto.')
        selected = [self._history_ids[iid] for iid in self.history_tree.selection() if iid in self._history_ids]
        if not selected:
            self.history_status_var.set('Select one or more transactions first.')
            return
        protected = {row['id'] for row in self._review if not row.get('editable', True)}
        skipped = [txn_id for txn_id in selected if mode == 'include' and txn_id in protected]
        eligible = [txn_id for txn_id in selected if txn_id not in skipped]
        if not eligible:
            self.history_status_var.set('These records must stay excluded from training. Review the automatic reason below.')
            return
        for txn_id in eligible:
            self.included_ids.discard(txn_id)
            self.excluded_ids.discard(txn_id)
            if mode == 'include':
                self.included_ids.add(txn_id)
            elif mode == 'exclude':
                self.excluded_ids.add(txn_id)
        self._invalidate('History overrides changed. Click Refresh to update the forecast.')
        self._refresh_history()
        self.history_tree.selection_set([iid for iid, txn_id in self._history_ids.items() if txn_id in selected])
        if skipped:
            self.history_status_var.set(f'{len(skipped)} protected record(s) remain excluded. Other selected overrides were applied.')

    def set_month_override(self, excluded):
        selected = self.month_tree.selection()
        if not selected:
            self.history_status_var.set('Select one or more training months first.')
            return
        for month in selected:
            if excluded:
                self.excluded_months.add(month)
            else:
                self.excluded_months.discard(month)
        self._invalidate('Training months changed. Click Refresh to update the forecast.')
        self._refresh_history()
        self.month_tree.selection_set([month for month in selected if self.month_tree.exists(month)])
