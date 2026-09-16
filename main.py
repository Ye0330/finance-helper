"""Desktop finance ledger with period summaries and selectable charts."""
import argparse
import os
import sys
from datetime import date, datetime, time
from decimal import Decimal
from pathlib import Path


def _use_project_environment():
    """Use the installed project dependencies when this file is launched directly."""
    environment = Path(__file__).resolve().parent / '.venv'
    if Path(sys.prefix).resolve() == environment.resolve():
        return
    if os.name == 'nt':
        executable = 'pythonw.exe' if Path(sys.executable).stem.lower() == 'pythonw' else 'python.exe'
        interpreter = environment / 'Scripts' / executable
    else:
        interpreter = environment / 'bin' / 'python'
    if interpreter.is_file():
        os.execv(str(interpreter), [str(interpreter), str(Path(__file__).resolve()), *sys.argv[1:]])


if __name__ == '__main__':
    _use_project_environment()


import tkinter as tk
from tkinter import filedialog, messagebox, ttk

from chart_options import BUCKET_LABELS, CHART_TYPES
from categories import (CATEGORIES, OUTFLOW_CATEGORIES, categories_for_bucket,
                        category_buckets, is_interest_category)
from finance_stats import (budget_balances, bucket_key, category_key, filter_transactions, month_bounds,
                           month_comparison, monthly_series, resolve_period,
                           shift_month, summarize)
from ledger import (AllocationMode, AllocationPolicy, Bucket, ExcelStorage,
                    Ledger, Transaction, TxnType, validate_amount)
from prediction_ui import PredictionPanel

PERIOD_MODES = {'Month': 'month', 'Last 6 months': '6months',
                'Last 12 months': '12months', 'Custom dates': 'custom', 'All': 'all'}
FLOW_LABELS = {'All flows': None, 'Income': 'Income', 'Outflow': 'Outflow'}
BUCKET_CHOICES = {label: key for key, label in BUCKET_LABELS.items()}


def money(amount):
    return f'-${abs(amount):,.2f}' if amount < 0 else f'${amount:,.2f}'


def default_ledger_path():
    """Use the project's ledger unless a different path is supplied explicitly."""
    return Path(__file__).resolve().with_name('ledger.xlsx')


class FinanceApp(tk.Tk):
    def __init__(self, auto_load_path=None):
        super().__init__()
        self.title('Finance Helper · Personal Finance')
        width = min(1360, self.winfo_screenwidth() - 60)
        height = min(900, self.winfo_screenheight() - 80)
        self.geometry(f'{width}x{height}')
        self.minsize(1060, 700)
        self.ledger = None
        self.chart_canvas = None
        self.figure = None
        self._chart_dirty = True
        self.period_start, self.period_end = resolve_period('all')
        self.applied_mode = 'all'
        self.applied_month = date.today().strftime('%Y-%m')
        self.period_summary = None
        self._selection_source = None
        self._explicit_bucket = None
        self._form_flow = 'Outflow'
        self._interest_previous_mode = None
        self._interest_previous_bucket = None
        self.setup_style()
        self.setup_ui()
        self.update_form()
        self.update_period_controls()
        if auto_load_path:
            self.path_var.set(str(auto_load_path))
            self.status_var.set('Loading ledger…')
            self.update_idletasks()
            self.load_file()

    def setup_style(self):
        style = ttk.Style(self)
        style.theme_use('clam')
        self.configure(background='#eff3f8')
        self.option_add('*Font', ('Segoe UI', 10))
        style.configure('.', font=('Segoe UI', 10))
        style.configure('TFrame', background='#eff3f8')
        style.configure('TLabel', background='#eff3f8', foreground='#24334b')
        style.configure('TLabelframe', background='#eff3f8', bordercolor='#d9e2ee')
        style.configure('TLabelframe.Label', background='#eff3f8', foreground='#24334b')
        style.configure('TButton', padding=(10, 6))
        style.configure('Accent.TButton', background='#087e8b', foreground='white')
        style.map('Accent.TButton', background=[('active', '#066675')])
        style.configure('TNotebook', background='#eff3f8', borderwidth=0)
        style.configure('TNotebook.Tab', padding=(22, 10))
        style.map('TNotebook.Tab', background=[('selected', 'white')],
                  foreground=[('selected', '#087e8b')])
        style.configure('Treeview', rowheight=30, background='white', fieldbackground='white')
        style.configure('Treeview.Heading', padding=7, font=('Segoe UI', 10, 'bold'))
        style.configure('Title.TLabel', font=('Segoe UI', 19, 'bold'))
        style.configure('Muted.TLabel', foreground='#63758b', font=('Segoe UI', 9))
        style.configure('Card.TFrame', background='white')
        style.configure('Card.TLabel', background='white', foreground='#63758b')
        style.configure('Value.TLabel', background='white', foreground='#087e8b',
                        font=('Segoe UI', 21, 'bold'))

    def setup_ui(self):
        header = ttk.Frame(self, padding=(20, 14, 20, 8))
        header.pack(fill='x')
        ttk.Label(header, text='Finance Helper', style='Title.TLabel').pack(side='left')
        ttk.Label(header, text='Track your money. Understand your spending.', style='Muted.TLabel').pack(side='left', padx=20)
        filebar = ttk.Frame(self, padding=(20, 0, 20, 12))
        filebar.pack(fill='x')
        ttk.Label(filebar, text='Ledger').pack(side='left', padx=(0, 10))
        self.path_var = tk.StringVar()
        ttk.Entry(filebar, textvariable=self.path_var).pack(side='left', fill='x', expand=True)
        ttk.Button(filebar, text='Browse…', command=self.browse_file).pack(side='left', padx=6)
        ttk.Button(filebar, text='Load / Create', command=self.load_file).pack(side='left')

        body = ttk.Frame(self, padding=(20, 0, 20, 12))
        body.pack(fill='both', expand=True)
        left = ttk.Frame(body)
        left.pack(side='left', fill='y', padx=(0, 18))
        self.setup_entry_form(left)
        self.setup_policy(left)
        right = ttk.Frame(body)
        right.pack(side='left', fill='both', expand=True)
        self.setup_period_filter(right)
        self.notebook = ttk.Notebook(right)
        self.notebook.pack(fill='both', expand=True, pady=(6, 0))
        self.overview_tab = ttk.Frame(self.notebook, padding=12)
        self.chart_tab = ttk.Frame(self.notebook, padding=12)
        self.history_tab = ttk.Frame(self.notebook, padding=12)
        self.prediction_tab = PredictionPanel(self.notebook)
        for tab, label in [(self.overview_tab, 'Overview'), (self.chart_tab, 'Charts'),
                           (self.history_tab, 'Transactions'), (self.prediction_tab, 'Prediction')]:
            self.notebook.add(tab, text=label)
        self.setup_overview()
        self.setup_charts()
        self.setup_history()
        self.notebook.bind('<<NotebookTabChanged>>', self.on_tab_changed)
        self.status_var = tk.StringVar(value='Load a ledger, or enter a new .xlsx path to create one.')
        ttk.Label(self, textvariable=self.status_var, style='Muted.TLabel',
                  padding=(20, 4, 20, 10), wraplength=1100).pack(fill='x')

    def setup_entry_form(self, parent):
        form = ttk.LabelFrame(parent, text='New entry', padding=14)
        form.pack(fill='x')
        form.columnconfigure(1, weight=1)
        self.txn_type = tk.StringVar(value='Outflow')
        self.alloc_mode = tk.StringVar(value=AllocationMode.DIRECT.value)
        self.bucket_var = tk.StringVar()
        self.amount_var = tk.StringVar()
        self.date_var = tk.StringVar(value=date.today().isoformat())
        self.source_var = tk.StringVar()
        self.category_var = tk.StringVar()
        types = ttk.Frame(form)
        types.grid(row=0, column=0, columnspan=2, sticky='w', pady=(0, 10))
        for label, value in [('Outflow', 'Outflow'), ('Income', 'Income')]:
            ttk.Radiobutton(types, text=label, variable=self.txn_type, value=value,
                            command=self.update_form).pack(side='left', padx=(0, 14))
        for row, (label, variable) in enumerate([
            ('Amount ($)', self.amount_var), ('Date', self.date_var),
            ('Description', self.source_var)], start=1):
            ttk.Label(form, text=label).grid(row=row, column=0, sticky='w', pady=7)
            ttk.Entry(form, textvariable=variable, width=18).grid(row=row, column=1, sticky='ew', padx=(8, 0))
        ttk.Label(form, text='Budget Bucket').grid(row=4, column=0, sticky='w', pady=7)
        self.bucket_menu = ttk.Combobox(form, textvariable=self.bucket_var, state='readonly', width=20,
                                         values=[BUCKET_LABELS[b.value] for b in Bucket])
        self.bucket_menu.grid(row=4, column=1, sticky='ew', padx=(8, 0))
        self.bucket_menu.bind('<<ComboboxSelected>>', self.on_budget_bucket_selected)
        self.split_chk = ttk.Checkbutton(form, text='Split income using ratios', variable=self.alloc_mode,
                                         onvalue=AllocationMode.AUTO_SPLIT.value,
                                         offvalue=AllocationMode.DIRECT.value, command=self.on_allocation_mode_changed)
        self.split_chk.grid(row=5, column=0, columnspan=2, sticky='w', pady=5)
        ttk.Label(form, text='Category').grid(row=6, column=0, sticky='w', pady=7)
        self.category_menu = ttk.Combobox(form, textvariable=self.category_var,
            values=OUTFLOW_CATEGORIES, state='readonly', width=20)
        self.category_menu.grid(row=6, column=1, sticky='ew', padx=(8, 0))
        self.category_menu.bind('<<ComboboxSelected>>', self.on_category_selected)
        self.selection_hint_var = tk.StringVar()
        ttk.Label(form, textvariable=self.selection_hint_var,
                  style='Muted.TLabel', wraplength=250).grid(row=7, column=0, columnspan=2, sticky='w', pady=8)
        ttk.Button(form, text='Reset selection', command=self.reset_selection).grid(
            row=8, column=0, sticky='ew', padx=(0, 8), pady=(4, 0))
        ttk.Button(form, text='Save entry', style='Accent.TButton', command=self.add_txn).grid(
            row=8, column=1, sticky='ew', pady=(4, 0))

    def setup_policy(self, parent):
        frame = ttk.LabelFrame(parent, text='Allocation ratios (%)', padding=14)
        frame.pack(fill='x', pady=(16, 0))
        frame.columnconfigure(1, weight=1)
        self.ratio_vars = {}
        for row, bucket in enumerate(Bucket):
            ttk.Label(frame, text=BUCKET_LABELS[bucket.value]).grid(row=row, column=0, sticky='w', pady=4)
            variable = tk.StringVar(value='0')
            self.ratio_vars[bucket] = variable
            ttk.Entry(frame, textvariable=variable, width=8).grid(row=row, column=1, sticky='e', padx=8)
        ttk.Button(frame, text='Update ratios', command=self.save_policy).grid(
            row=4, column=0, columnspan=2, sticky='ew', pady=(10, 4))
        ttk.Label(frame, text='Ratios are normalized to 100%. Historical auto-split income uses the current ratios.',
                  style='Muted.TLabel', wraplength=245).grid(row=5, column=0, columnspan=2, sticky='w')

    def setup_period_filter(self, parent):
        frame = ttk.LabelFrame(parent, text='Reporting period · Overview, Charts & Transactions', padding=(12, 8))
        self.period_frame = frame
        frame.pack(fill='x')
        self.period_mode = tk.StringVar(value='All')
        self.month_var = tk.StringVar(value=date.today().strftime('%Y-%m'))
        self.start_var = tk.StringVar(value=self.period_start.isoformat())
        self.end_var = tk.StringVar(value=self.period_end.isoformat())
        row = ttk.Frame(frame)
        row.pack(fill='x')
        mode = ttk.Combobox(row, textvariable=self.period_mode, values=list(PERIOD_MODES),
                            state='readonly', width=15)
        mode.pack(side='left')
        mode.bind('<<ComboboxSelected>>', self.on_period_mode)
        self.month_controls = ttk.Frame(row)
        ttk.Button(self.month_controls, text='‹', width=2,
                   command=lambda: self.move_month(-1)).pack(side='left', padx=(8, 2))
        self.month_menu = ttk.Combobox(self.month_controls, textvariable=self.month_var, width=9)
        self.month_menu.pack(side='left')
        self.month_menu.bind('<<ComboboxSelected>>', self.apply_period)
        self.month_menu.bind('<Return>', self.apply_period)
        ttk.Button(self.month_controls, text='›', width=2,
                   command=lambda: self.move_month(1)).pack(side='left', padx=2)
        self.custom_controls = ttk.Frame(row)
        for label, variable in [('From', self.start_var), ('To', self.end_var)]:
            ttk.Label(self.custom_controls, text=label).pack(side='left', padx=(8, 3))
            entry = ttk.Entry(self.custom_controls, textvariable=variable, width=11)
            entry.pack(side='left')
            entry.bind('<Return>', self.apply_period)
        ttk.Button(row, text='Apply', command=self.apply_period).pack(side='right')
        self.period_label_var = tk.StringVar(value='')
        ttk.Label(frame, textvariable=self.period_label_var, style='Muted.TLabel').pack(anchor='w', pady=(6, 0))
        self.update_period_label()

    def setup_overview(self):
        cards = ttk.Frame(self.overview_tab)
        cards.pack(fill='x')
        self.card_vars, self.card_labels = {}, {}
        for i, (key, title) in enumerate([
            ('income', 'Income'), ('outflow', 'Total outflow (incl. investments)'), ('available', 'Total available'),
            ('living', 'Living bucket outflow'), ('max_outflow', 'Largest outflow'), ('count', 'Transactions')]):
            cards.columnconfigure(i % 3, weight=1, uniform='card')
            card = ttk.Frame(cards, padding=(14, 10), style='Card.TFrame')
            card.grid(row=i // 3, column=i % 3, sticky='nsew', padx=4, pady=4)
            ttk.Label(card, text=title, style='Card.TLabel', wraplength=190).pack(anchor='w')
            variable = tk.StringVar(value='—')
            label = ttk.Label(card, textvariable=variable, style='Value.TLabel')
            label.pack(anchor='w', pady=(4, 0))
            self.card_vars[key], self.card_labels[key] = variable, label
            if key == 'available':
                self.available_scope_var = tk.StringVar(value='All records')
                ttk.Label(card, textvariable=self.available_scope_var,
                          style='Card.TLabel', font=('Segoe UI', 9)).pack(anchor='w', pady=(2, 0))
        self.insight_var = tk.StringVar(value='Load a ledger to see a summary for the selected period.')
        ttk.Label(self.overview_tab, textvariable=self.insight_var, wraplength=730,
                  padding=(4, 12), justify='left').pack(fill='x')
        self.comparison_var = tk.StringVar(value='')
        ttk.Label(self.overview_tab, textvariable=self.comparison_var, wraplength=730,
                  style='Muted.TLabel', padding=(4, 0, 4, 10)).pack(fill='x')
        tablebar = ttk.Frame(self.overview_tab)
        tablebar.pack(fill='x', pady=(2, 6))
        self.summary_title_var = tk.StringVar(value='Budget bucket summary')
        ttk.Label(tablebar, textvariable=self.summary_title_var,
                  font=('Segoe UI', 11, 'bold')).pack(side='left')
        self.summary_scope = tk.StringVar(value='All records')
        scope = ttk.Combobox(tablebar, textvariable=self.summary_scope,
                             values=['Selected period', 'All records'], state='readonly', width=17)
        scope.pack(side='right')
        scope.bind('<<ComboboxSelected>>', self.refresh_bucket_table)
        self.summary_group = tk.StringVar(value='Budget buckets')
        grouping = ttk.Combobox(tablebar, textvariable=self.summary_group,
            values=['Budget buckets', 'Categories'], state='readonly', width=16)
        grouping.pack(side='right', padx=8)
        grouping.bind('<<ComboboxSelected>>', self.refresh_bucket_table)
        self.balance_note_var = tk.StringVar(value=
            'Available includes earlier balances. Interest increases Allocated and Used/Saved together, leaving Available unchanged.')
        ttk.Label(self.overview_tab, textvariable=self.balance_note_var,
                  style='Muted.TLabel', wraplength=730, padding=(4, 8)).pack(side='bottom', fill='x')
        self.dash_tree = self.make_tree(self.overview_tab,
            [('bucket', 'Budget Bucket', 190), ('allocated', 'Allocated', 145),
             ('spent', 'Used/Saved', 145), ('available', 'Available', 145)], height=5, expand=True)
        self.dash_tree.tag_configure('negative', foreground='#b94a48')

    def setup_charts(self):
        row = ttk.Frame(self.chart_tab)
        row.pack(fill='x', pady=(0, 8))
        self.chart_topic = tk.StringVar(value='Income vs outflow')
        self.chart_type = tk.StringVar(value=CHART_TYPES['Income vs outflow'][0])
        topic = ttk.Combobox(row, textvariable=self.chart_topic, values=list(CHART_TYPES),
                             state='readonly', width=28)
        topic.pack(side='left')
        topic.bind('<<ComboboxSelected>>', self.on_chart_topic)
        self.chart_type_menu = ttk.Combobox(row, textvariable=self.chart_type,
            values=CHART_TYPES['Income vs outflow'], state='readonly', width=18)
        self.chart_type_menu.pack(side='left', padx=8)
        self.chart_type_menu.bind('<<ComboboxSelected>>', self.render_chart)
        self.export_button = ttk.Button(row, text='Save PNG', command=self.export_chart, state='disabled')
        self.export_button.pack(side='right')
        ttk.Label(self.chart_tab, text='Trends are grouped by month within the reporting period.',
                  style='Muted.TLabel').pack(anchor='w', pady=(0, 6))
        self.chart_host = ttk.Frame(self.chart_tab)
        self.chart_host.pack(fill='both', expand=True)
        self.chart_placeholder = ttk.Label(self.chart_host, text='Load a ledger to explore charts.', anchor='center')
        self.chart_placeholder.pack(fill='both', expand=True)

    def setup_history(self):
        row = ttk.Frame(self.history_tab)
        row.pack(fill='x', pady=(0, 10))
        self.history_flow = tk.StringVar(value='All flows')
        self.history_bucket = tk.StringVar(value='All buckets')
        self.history_category = tk.StringVar(value='All categories')
        for label, variable, choices, width in [
            ('Flow', self.history_flow, list(FLOW_LABELS), 12),
            ('Budget Bucket', self.history_bucket, ['All buckets', *BUCKET_CHOICES, 'Auto-split income'], 20),
            ('Category', self.history_category, ['All categories', *CATEGORIES], 21)]:
            control = ttk.Frame(row)
            control.pack(side='left', padx=(0, 8))
            ttk.Label(control, text=label, style='Muted.TLabel').pack(anchor='w')
            combo = ttk.Combobox(control, textvariable=variable, values=choices, state='readonly', width=width)
            combo.pack()
            combo.bind('<<ComboboxSelected>>', self.refresh_history)
            if variable is self.history_category:
                self.history_category_menu = combo
        ttk.Label(self.history_tab, text='These filters apply to the transaction table only.',
                  style='Muted.TLabel').pack(anchor='w', pady=(0, 8))
        self.hist_tree = self.make_tree(self.history_tab,
            [('id', 'ID', 45), ('date', 'Date', 105), ('flow', 'Flow', 60),
             ('amount', 'Amount ($)', 100), ('bucket', 'Budget Bucket', 145),
             ('category', 'Category', 155), ('source', 'Description', 190)], height=12, expand=True)
        self.history_count_var = tk.StringVar(value='0 transactions')
        footer = ttk.Frame(self.history_tab)
        footer.pack(fill='x', pady=(8, 0))
        ttk.Label(footer, textvariable=self.history_count_var, style='Muted.TLabel').pack(side='left')
        ttk.Button(footer, text='Delete selected entry', command=self.delete_txn).pack(side='right')

    @staticmethod
    def make_tree(parent, columns, height, expand=False):
        frame = ttk.Frame(parent)
        frame.pack(fill='both' if expand else 'x', expand=expand)
        frame.columnconfigure(0, weight=1)
        frame.rowconfigure(0, weight=1)
        tree = ttk.Treeview(frame, columns=[key for key, _, _ in columns], show='headings',
                            height=height, selectmode='browse')
        for key, title, width in columns:
            tree.heading(key, text=title)
            tree.column(key, width=width, minwidth=min(width, 75),
                        anchor='e' if key in ('amount', 'allocated', 'spent', 'available') else 'w')
        tree.grid(row=0, column=0, sticky='nsew')
        vertical = ttk.Scrollbar(frame, orient='vertical', command=tree.yview)
        vertical.grid(row=0, column=1, sticky='ns')
        horizontal = ttk.Scrollbar(frame, orient='horizontal', command=tree.xview)
        horizontal.grid(row=1, column=0, sticky='ew')
        tree.configure(yscrollcommand=vertical.set, xscrollcommand=horizontal.set)
        return tree

    def update_form(self):
        flow = self.txn_type.get()
        if flow != self._form_flow:
            self._form_flow = flow
            self.reset_selection()
            return
        options = categories_for_bucket(flow)
        if self._selection_source == 'bucket':
            options = categories_for_bucket(flow, BUCKET_CHOICES.get(self.bucket_var.get()))
        self.category_menu.configure(values=options)
        if self.category_var.get() not in options:
            self.category_var.set('')
        category = self.category_var.get()
        interest = flow == 'Income' and is_interest_category(category)
        if not interest and self._interest_previous_mode is not None:
            self.alloc_mode.set(self._interest_previous_mode)
            self.bucket_var.set(self._interest_previous_bucket)
            self._interest_previous_mode = None
            self._interest_previous_bucket = None
        split = flow == 'Income' and self.alloc_mode.get() == AllocationMode.AUTO_SPLIT.value and not interest
        if flow == 'Income':
            self.split_chk.grid()
            if interest:
                if self._interest_previous_mode is None:
                    self._interest_previous_mode = self.alloc_mode.get()
                    self._interest_previous_bucket = self.bucket_var.get()
                self.alloc_mode.set(AllocationMode.DIRECT.value)
                self.bucket_var.set(BUCKET_LABELS['Saving'])
                self.split_chk.configure(state='disabled', text='Interest is automatically saved')
            else:
                self.split_chk.configure(state='normal', text='Split income using ratios')
        else:
            self.split_chk.grid_remove()

        allowed = category_buckets(category, flow)
        if len(allowed) == 1 and not split:
            self.bucket_var.set(BUCKET_LABELS[allowed[0]])
        elif allowed and not split and self._selection_source == 'category':
            # A shared category needs a deliberate choice, not a previous category's default.
            self.bucket_var.set(BUCKET_LABELS[self._explicit_bucket] if self._explicit_bucket in allowed else '')
        bucket = BUCKET_CHOICES.get(self.bucket_var.get())
        locked = bool(category and bucket in allowed)
        self.bucket_menu.configure(state='disabled' if split or locked else 'readonly')
        if interest:
            hint = 'Interest increases Allocated and Used/Saved in Savings equally. Available stays unchanged.'
        elif split:
            hint = 'Income will be split using ratios. Choose an income category.'
        elif locked:
            hint = 'Budget bucket locked by category. Reset selection to choose a bucket first.'
        elif category:
            hint = 'This category is shared. Choose its budget bucket.'
        elif self._selection_source == 'bucket':
            hint = 'Categories are filtered to this budget bucket.'
        else:
            hint = 'Choose a category or a budget bucket first.'
        self.selection_hint_var.set(hint)

    def reset_selection(self):
        """Start either selection order again without clearing the entry details."""
        if self._interest_previous_mode is not None:
            self.alloc_mode.set(self._interest_previous_mode)
        self._interest_previous_mode = None
        self._interest_previous_bucket = None
        self._selection_source = None
        self._explicit_bucket = None
        self.bucket_var.set('')
        self.category_var.set('')
        self.update_form()

    def on_allocation_mode_changed(self):
        # Ratio allocation has no single bucket to filter categories by.
        self._selection_source = 'category' if self.category_var.get() else None
        self._explicit_bucket = None
        self.bucket_var.set('')
        self.update_form()

    def on_budget_bucket_selected(self, event=None):
        self._explicit_bucket = BUCKET_CHOICES.get(self.bucket_var.get())
        if self._selection_source is None:
            self._selection_source = 'bucket'
        self.update_form()

    def on_category_selected(self, event=None):
        if self._selection_source is None:
            self._selection_source = 'category'
        self.update_form()

    def update_period_controls(self):
        self.month_controls.pack_forget()
        self.custom_controls.pack_forget()
        if self.period_mode.get() == 'Month':
            self.month_controls.pack(side='left')
        elif self.period_mode.get() == 'Custom dates':
            self.custom_controls.pack(side='left')

    def on_period_mode(self, event=None):
        self.update_period_controls()
        self.apply_period()

    def move_month(self, delta):
        try:
            first, _ = month_bounds(self.month_var.get().strip())
            self.month_var.set(shift_month(first, delta).strftime('%Y-%m'))
            self.apply_period()
        except ValueError as exc:
            messagebox.showerror('Invalid month', str(exc), parent=self)

    def apply_period(self, event=None):
        try:
            mode = PERIOD_MODES[self.period_mode.get()]
            start, end = resolve_period(mode, self.month_var.get().strip(),
                self.start_var.get().strip(), self.end_var.get().strip(),
                transactions=self.ledger.transactions if self.ledger else [])
        except (ValueError, KeyError) as exc:
            messagebox.showerror('Invalid date range', str(exc), parent=self)
            return False
        self.period_start, self.period_end = start, end
        self.applied_mode, self.applied_month = mode, self.month_var.get().strip()
        self.update_period_label()
        self.refresh_views()
        return True

    def update_period_label(self):
        label = f'{self.period_start:%Y-%m-%d} to {self.period_end:%Y-%m-%d}'
        if self.applied_mode == 'all':
            label = f'All records · {label}' if self.ledger and self.ledger.transactions else 'All records · No transactions'
        elif self.period_end == date.today():
            label += ' · Through today'
        self.period_label_var.set(label)

    def browse_file(self):
        path = filedialog.askopenfilename(parent=self, filetypes=[('Excel ledger', '*.xlsx')])
        if path:
            self.path_var.set(path)
            self.load_file()

    def load_file(self):
        path = self.path_var.get().strip()
        if not path:
            self.browse_file()
            return
        try:
            candidate = Ledger(ExcelStorage(str(Path(path).expanduser().resolve())))
        except Exception as exc:
            self.status_var.set('Could not load ledger. Choose a valid .xlsx file and try again.')
            messagebox.showerror('Could not load ledger', str(exc), parent=self)
            return
        self.ledger = candidate
        self.reset_selection()
        self.path_var.set(candidate.storage.path)
        self.refresh()
        self.status_var.set(f'Loaded {len(candidate.transactions)} transactions · {candidate.storage.path}')
        if candidate.storage.load_warnings:
            warnings = candidate.storage.load_warnings
            self.status_var.set(f'Loaded {len(candidate.transactions)} transactions with {len(warnings)} data notices.')
            messagebox.showwarning('Ledger data notices', '\n'.join(warnings[:10]) +
                                   ('\nReview the workbook for additional details.' if len(warnings) > 10 else ''), parent=self)

    def refresh(self):
        if not self.ledger:
            return
        self.prediction_tab.set_ledger(self.ledger)
        for bucket, value in self.ledger.policy.ratios.items():
            self.ratio_vars[bucket].set(f'{value * 100:.4f}'.rstrip('0').rstrip('.'))
        months = {t.timestamp.strftime('%Y-%m') for t in self.ledger.transactions}
        months.add(date.today().strftime('%Y-%m'))
        self.month_menu.configure(values=sorted(months, reverse=True))
        historic_categories = {category_key(txn) for txn in self.ledger.transactions}
        choices = ['All categories', *CATEGORIES, *sorted(historic_categories - set(CATEGORIES))]
        self.history_category_menu.configure(values=choices)
        if self.history_category.get() not in choices:
            self.history_category.set('All categories')
        self.refresh_views()
        if self.notebook.select() == str(self.prediction_tab):
            self.prediction_tab.activate()

    def on_tab_changed(self, event=None):
        selected = self.notebook.select()
        if selected == str(self.prediction_tab):
            self.period_frame.pack_forget()
            self.prediction_tab.activate()
        elif not self.period_frame.winfo_manager():
            self.period_frame.pack(fill='x', before=self.notebook)
        if selected == str(self.chart_tab) and self._chart_dirty:
            self.render_chart()

    def refresh_views(self):
        if not self.ledger:
            return
        if self.applied_mode == 'all':
            self.period_start, self.period_end = resolve_period('all', transactions=self.ledger.transactions)
            self.update_period_label()
        self.period_summary = summarize(self.ledger.transactions, self.period_start,
                                        self.period_end, self.ledger.policy.ratios)
        summary = self.period_summary
        living = next(row['spent'] for row in summary['buckets'] if row['bucket'] == 'Living')
        for key, variable in self.card_vars.items():
            if key == 'available':
                continue  # Updated with the bucket balances and their selected scope below.
            value = living if key == 'living' else summary[key]
            variable.set(str(value) if key == 'count' else money(value))
        if not summary['count']:
            self.insight_var.set('No transactions in this period. Choose another month or add an entry.')
        else:
            text = f"This period: {summary['count']} transactions, {money(summary['income'])} income and {money(summary['outflow'])} total outflow."
            if summary['outflow'] > 0:
                top = max(summary['categories'], key=lambda row: row['spent'])
                text += f"\nLargest outflow category: {top['category']} at {money(top['spent'])} ({top['spent'] / summary['outflow']:.1%} of total outflow)."
            self.insight_var.set(text)
        self.refresh_comparison()
        self.refresh_bucket_table()
        self.refresh_history()
        self._chart_dirty = True
        if self.notebook.select() == str(self.chart_tab):
            self.render_chart()

    def refresh_comparison(self):
        if self.applied_mode != 'month':
            self.comparison_var.set('Select Month to compare total outflow with the previous month.')
            return
        try:
            comparison = month_comparison(self.ledger.transactions, self.applied_month)
        except ValueError:
            self.comparison_var.set('No previous month is available for comparison.')
            return
        label = 'same period last month' if comparison['partial'] else 'previous month'
        span = f"{comparison['previous_start']:%Y-%m-%d} to {comparison['previous_end']:%Y-%m-%d}"
        if comparison['current']['count'] == 0:
            text = 'No transactions in this period; comparison is unavailable.'
        elif comparison['percent'] is None:
            text = f"Outflow in the {label} was $0; percentage change is unavailable. Amount change: {money(comparison['delta'])}."
        else:
            delta = comparison['delta']
            direction = 'increased' if delta > 0 else 'decreased' if delta < 0 else 'is unchanged'
            text = f"Outflow {direction}"
            text += f" by {money(abs(delta))} ({abs(comparison['percent']):.1f}%) compared with the {label}." if delta else f' compared with the {label}.'
        self.comparison_var.set(f'{text}\nComparison period: {span}')

    def refresh_bucket_table(self, event=None):
        if not self.ledger:
            return
        all_records = self.summary_scope.get() == 'All records'
        start, end = ((date.min, date.max) if all_records else (self.period_start, self.period_end))
        balances = budget_balances(self.ledger.transactions, start, end, self.ledger.policy.ratios)
        # Sum the same cent-rounded balances shown in the table, including carry-forward.
        total_available = sum((Decimal(str(row['available'])) for row in balances), Decimal('0.00'))
        self.card_vars['available'].set(money(total_available))
        self.card_labels['available'].configure(foreground='#b94a48' if total_available < 0 else '#087e8b')
        self.available_scope_var.set('All records' if all_records else f'Through {end:%Y-%m-%d}')
        children = self.dash_tree.get_children()
        if children:
            self.dash_tree.delete(*children)
        if self.summary_group.get() == 'Categories':
            self.summary_title_var.set('Category outflow')
            self.balance_note_var.set('Category totals include recorded outflow. Select Budget buckets to view available funds.')
            columns = [('category', 'Category', 190), ('spent', 'Total outflow', 125),
                       ('share', 'Share of outflow', 130), ('count', 'Transactions', 110)]
        else:
            self.summary_title_var.set('Budget bucket summary')
            scope = 'All records' if all_records else 'Selected period'
            balance_date = 'all recorded dates' if all_records else f'{self.period_end:%Y-%m-%d}'
            self.balance_note_var.set(f'Allocated and Used/Saved: {scope}. Available: balance through {balance_date}, including prior balances.\n'
                'Interest increases Allocated and Used/Saved equally in Savings; Available stays unchanged. Used/Saved includes investments and savings transfers.')
            columns = [('bucket', 'Budget Bucket', 190), ('allocated', 'Allocated', 145),
                       ('spent', 'Used/Saved', 145), ('available', 'Available', 145)]
        self.dash_tree.configure(columns=[key for key, _, _ in columns])
        for key, title, width in columns:
            self.dash_tree.heading(key, text=title)
            self.dash_tree.column(key, width=width, minwidth=80,
                                  anchor='w' if key in ('category', 'bucket') else 'e')
        if self.summary_group.get() == 'Categories':
            summary = (summarize(self.ledger.transactions, date.min, date.max, self.ledger.policy.ratios)
                       if all_records else self.period_summary)
            for row in sorted(summary['categories'], key=lambda item: (-item['spent'], item['category'])):
                share = row['spent'] / summary['outflow'] if summary['outflow'] else 0
                self.dash_tree.insert('', 'end', values=(row['category'], money(row['spent']),
                                                        f'{share:.1%}', row['count']))
            return
        for row in balances:
            self.dash_tree.insert('', 'end', values=(BUCKET_LABELS[row['bucket']],
                money(row['allocated']), money(row['used_saved']), money(row['available'])),
                tags=('negative',) if row['available'] < 0 else ())

    def refresh_history(self, event=None):
        if not self.ledger:
            return
        bucket_label = self.history_bucket.get()
        bucket = 'Split' if bucket_label == 'Auto-split income' else BUCKET_CHOICES.get(bucket_label)
        category = None if self.history_category.get() == 'All categories' else self.history_category.get()
        txns = filter_transactions(self.ledger.transactions, self.period_start, self.period_end,
                                    FLOW_LABELS.get(self.history_flow.get()), bucket, category)
        children = self.hist_tree.get_children()
        if children:
            self.hist_tree.delete(*children)
        for txn in sorted(txns, key=lambda t: (t.timestamp.isoformat(), t.txn_id), reverse=True):
            key = bucket_key(txn)
            self.hist_tree.insert('', 'end', values=(txn.txn_id, txn.timestamp.strftime('%Y-%m-%d'),
                'Income' if txn.txn_type == TxnType.INCOME else 'Outflow', f'{txn.amount:,.2f}',
                'Auto-split' if key == 'Split' else BUCKET_LABELS[key], category_key(txn), txn.source))
        self.history_count_var.set(f'{len(txns)} transactions · Within the reporting period')

    def on_chart_topic(self, event=None):
        options = CHART_TYPES[self.chart_topic.get()]
        self.chart_type_menu.configure(values=options)
        if self.chart_type.get() not in options:
            self.chart_type.set(options[0])
        self.render_chart()

    def render_chart(self, event=None):
        if not self.ledger or self.period_summary is None:
            return
        # Import plotting only when a chart is requested, keeping startup light.
        from matplotlib.backends.backend_tkagg import FigureCanvasTkAgg
        from charting import create_figure

        series = monthly_series(self.ledger.transactions, self.period_start, self.period_end,
                                 self.ledger.policy.ratios)
        figure = create_figure(self.chart_topic.get(), self.chart_type.get(), self.period_summary,
                                series, self.period_label_var.get())
        if self.chart_canvas is None:
            self.chart_placeholder.destroy()
            self.chart_canvas = FigureCanvasTkAgg(figure, master=self.chart_host)
            self.chart_canvas.get_tk_widget().pack(fill='both', expand=True)
        else:
            previous = self.figure
            if previous is not None:
                previous.clear()
                previous.set_canvas(None)
            self.chart_canvas.figure = figure
            figure.set_canvas(self.chart_canvas)
        self.figure = figure
        width, height = self.chart_host.winfo_width(), self.chart_host.winfo_height()
        if width > 1 and height > 1:
            figure.set_size_inches(width / figure.dpi, height / figure.dpi, forward=False)
        self.chart_canvas.draw()
        self._chart_dirty = False
        self.export_button.configure(state='normal')

    def export_chart(self):
        if self._chart_dirty:
            self.render_chart()
        if self.figure is None:
            return
        path = filedialog.asksaveasfilename(parent=self, title='Save chart', defaultextension='.png',
            initialfile=f'{self.chart_topic.get()}_{self.period_start}_{self.period_end}.png',
            filetypes=[('PNG image', '*.png')])
        if path:
            path = str(Path(path).with_suffix('.png'))
            try:
                self.figure.savefig(path, format='png', dpi=180, bbox_inches='tight', facecolor='white')
                self.status_var.set(f'Chart saved: {path}')
            except (OSError, ValueError) as exc:
                messagebox.showerror('Could not save chart', str(exc), parent=self)

    def require_ledger(self):
        if self.ledger is None:
            messagebox.showinfo('Load a ledger first', 'Load or create an Excel ledger using the controls above.', parent=self)
            return False
        return True

    def add_txn(self):
        if not self.require_ledger():
            return
        try:
            amount = validate_amount(self.amount_var.get().strip())
            entered_date = self.date_var.get().strip()
            txn_date = date.fromisoformat(entered_date)
            if txn_date.isoformat() != entered_date:
                raise ValueError('Use YYYY-MM-DD for the date.')
            txn_type = TxnType(self.txn_type.get())
            category = self.category_var.get()
            allowed_buckets = category_buckets(category, txn_type)
            if not allowed_buckets:
                raise ValueError('Select a category for this entry.')
            interest = txn_type == TxnType.INCOME and is_interest_category(category)
            split = (txn_type == TxnType.INCOME and self.alloc_mode.get() == AllocationMode.AUTO_SPLIT.value
                     and not interest)
            bucket = 'Saving' if interest else None if split else BUCKET_CHOICES.get(self.bucket_var.get())
            if not split and bucket not in allowed_buckets:
                raise ValueError('Select a budget bucket that matches the category. Use Reset selection to start again.')
            self.ledger.add(txn_type, amount, self.source_var.get().strip(), '',
                             bucket, timestamp=datetime.combine(txn_date, time.min), category=category)
        except (ValueError, KeyError) as exc:
            messagebox.showerror('Invalid entry', str(exc), parent=self)
            return
        except Exception as exc:
            messagebox.showerror('Save failed', f'Could not save the ledger. Check whether the file is open in another program.\n{exc}', parent=self)
            return
        self.amount_var.set('')
        self.source_var.set('')
        self.refresh()
        visible = self.period_start <= txn_date <= self.period_end
        self.status_var.set('Entry saved.' if visible else
                            f'Entry saved for {txn_date}. Change the reporting period to view it.')

    def save_policy(self):
        if not self.require_ledger():
            return
        try:
            values = [float(self.ratio_vars[b].get()) / 100 for b in Bucket]
            policy = AllocationPolicy(*values)
            self.ledger.storage.save_policy(policy)
            self.ledger.policy = policy
        except ValueError as exc:
            messagebox.showerror('Invalid ratios', str(exc), parent=self)
            return
        except Exception as exc:
            messagebox.showerror('Save failed', str(exc), parent=self)
            return
        self.refresh()
        self.status_var.set('Ratios updated. Auto-split income has been recalculated using the current ratios.')

    def delete_txn(self):
        selected = self.hist_tree.selection()
        if not selected or not self.ledger:
            return
        values = self.hist_tree.item(selected[0], 'values')
        if not messagebox.askyesno('Delete entry', f'Delete the {values[2].lower()} entry of ${values[3]} dated {values[1]}?', parent=self):
            return
        try:
            self.ledger.delete(int(values[0]))
        except Exception as exc:
            messagebox.showerror('Delete failed', str(exc), parent=self)
            return
        self.refresh()
        self.status_var.set('Entry deleted. Summaries updated.')

    def destroy(self):
        if self.figure is not None:
            self.figure.clear()
        super().destroy()


def main():
    parser = argparse.ArgumentParser(description='Finance Helper - Excel ledger and reporting')
    parser.add_argument('--ledger', '--path', dest='ledger', type=Path,
                        default=default_ledger_path(), help='Path to an .xlsx ledger')
    args = parser.parse_args()
    app = FinanceApp(auto_load_path=args.ledger)
    app.mainloop()


if __name__ == '__main__':
    main()
