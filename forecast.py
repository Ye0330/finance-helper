"""Pure, small-sample budget scenarios; no workbook or UI side effects.

Ranges are empirical P10/P90 scenarios, not calibrated prediction guarantees.
Actual balances always retain the complete ledger history through ``as_of``.
History review changes model training only. All public percentage inputs use
percentage points: 10 means an increase of 10 percent.
"""

import calendar
import math
import random
import re
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from decimal import Decimal, ROUND_HALF_UP
from statistics import median

from categories import is_interest_category
from finance_stats import (_amount, _field, _key, _transaction_date, bucket_key,
                           category_key, budget_balances)


TARGET_BUCKETS = ('Living', 'Self-Inv')
_ALL_BUCKETS = ('Living', 'Invest', 'Self-Inv', 'Saving')
_VECTOR_KEYS = ('income', 'income_Living', 'income_Self-Inv', 'Living', 'Self-Inv')


@dataclass
class BucketAssumptions:
    spending_pct: float = 0.0
    monthly_spending: float | None = None
    extra_income: float = 0.0
    extra_spending: float = 0.0
    reserve: float = 0.0
    opening_balance: float | None = None


@dataclass
class ForecastAssumptions:
    as_of: date
    history_months: int = 6
    income_pct: float = 0.0
    monthly_income: float | None = None
    extra_split_income: float = 0.0
    buckets: dict = field(default_factory=lambda: {key: BucketAssumptions() for key in TARGET_BUCKETS})
    included_ids: frozenset = field(default_factory=frozenset)
    excluded_ids: frozenset = field(default_factory=frozenset)
    excluded_months: frozenset = field(default_factory=frozenset)
    horizon_months: int = 1


def _money(value):
    return float(Decimal(str(value)).quantize(Decimal('0.01'), rounding=ROUND_HALF_UP))


def _number(value, name, *, optional=False, minimum=0):
    if value is None and optional:
        return None
    if isinstance(value, bool):
        raise ValueError(f'{name} must be a finite number.')
    try:
        result = float(value)
    except (ValueError, TypeError, OverflowError):
        raise ValueError(f'{name} must be a finite number.') from None
    if not math.isfinite(result) or (minimum is not None and result < minimum):
        suffix = f' at least {minimum}' if minimum is not None else ''
        raise ValueError(f'{name} must be a finite number{suffix}.')
    return result


def _date(value):
    if isinstance(value, datetime):
        value = value.date()
    if not isinstance(value, date) or value >= date(9999, 12, 1):
        raise ValueError('As-of date must be a date before December 9999 so the next month can be forecast.')
    return value


def _shift(value, offset):
    absolute = (value.year - 1) * 12 + value.month - 1 + offset
    if not 0 <= absolute < 9999 * 12:
        return None
    year, month = divmod(absolute, 12)
    return date(year + 1, month + 1, 1)


def _month(value):
    return f'{value.year:04d}-{value.month:02d}'


def _window(as_of, history_months):
    if not isinstance(history_months, int) or isinstance(history_months, bool) or history_months not in (3, 6, 12):
        raise ValueError('History months must be 3, 6, or 12.')
    return [_month(value) for offset in range(history_months, 0, -1)
            if (value := _shift(as_of, -offset)) is not None]


def _source(value):
    value = str(value or '').strip().casefold()
    # Recognize a merchant family, without inventing a billing date or a new plan.
    if re.search(r'\b(?:gpt|chatgpt|chagpt)\b', value):
        return 'ChatGPT'
    value = re.sub(r'\([^)]*\d[^)]*\)', '', value)
    return re.sub(r'\s+', ' ', value).strip()


def _records(transactions):
    result = []
    for index, txn in enumerate(transactions, 1):
        day, amount = _transaction_date(txn), _amount(txn)
        flow = _key(_field(txn, 'txn_type'))
        if day is None or amount is None or flow not in ('Income', 'Outflow'):
            continue
        if not math.isfinite(float(amount)):
            continue
        description = str(_field(txn, 'source', _field(txn, 'description', '')) or '').strip()
        result.append({'id': _field(txn, 'txn_id', _field(txn, 'id', index)), 'date': day,
                       'flow': flow, 'bucket': bucket_key(txn), 'amount': float(amount),
                       'description': description, 'category': category_key(txn),
                       'source_key': _source(description), 'txn': txn})
    return result


def _decision(record, as_of, last_salary):
    source = record['description'].casefold()
    category = record['category'].casefold()
    if record['flow'] == 'Income' and (is_interest_category(category) or re.fullmatch(r'(?:bank )?interest(?: paid| earned| income)?', source)):
        return False, 'Received interest is excluded from ordinary income forecasts.', False
    if record['flow'] == 'Income' and (category == 'scholarship' or re.search(r'\bscholarship\b', source)):
        return False, 'Scholarship income is excluded from prediction; past receipts remain in actual balances.', False
    if category in ('savings transfer', 'investment purchase', 'internal transfer', 'transfer'):
        return False, 'Savings, investments and internal transfers are outside modeled consumption.', False
    if re.search(r'\b(calibration|internal transfer|bank transfer|transfer from|transfer to|balance adjustment|opening balance)\b', source):
        return False, 'Calibration or internal transfer; never treated as recurring activity.', False
    if record['flow'] == 'Outflow' and record['bucket'] not in TARGET_BUCKETS:
        return False, 'Only Living and Self-improvement spending is forecast.', False
    salary = 'salary' in source or category == 'salary'
    if record['flow'] == 'Income' and salary and (as_of - last_salary.get(record['source_key'], record['date'])).days > 90:
        return False, 'Salary stream last seen more than 90 days ago; review before including.', True
    if record['flow'] == 'Income' and re.search(r'\b(gift|tax return|tax refund|referral|refer|selling|sell|sold|refund)\b', source):
        return False, 'Possible one-off income; include only if representative of the next month.', True
    if record['flow'] == 'Outflow' and re.search(r'\b(pc build|computer|laptop|standing desk|equipment|keyboard|monitor|headphones|printer|gpu|graphics card|motherboard|application fee|birthday)\b', source):
        return False, 'Possible one-off purchase; review rather than treating it as a recurring cost.', True
    return True, 'Ordinary recorded activity; amounts and recorded budget buckets are preserved.', True


def _review(records, as_of, history_months):
    months = set(_window(as_of, history_months))
    known = [record for record in records if record['date'] <= as_of]
    first = min((record['date'] for record in known), default=None)
    partial = _month(first) if first is not None and first.day != 1 else None
    last_salary = {}
    for record in known:
        if record['flow'] == 'Income' and ('salary' in record['description'].casefold() or record['category'].casefold() == 'salary'):
            key = record['source_key']
            last_salary[key] = max(record['date'], last_salary.get(key, date.min))
    result = []
    for record in known:
        if _month(record['date']) not in months:
            continue
        include, reason, editable = _decision(record, as_of, last_salary)
        if _month(record['date']) == partial:
            include, reason, editable = False, 'Initial ledger month is partial and is excluded from training.', False
        result.append({**record, 'default_include': include, 'reason': reason, '_editable': editable})
    return result


def review_history(transactions, as_of, history_months=6):
    """Return reviewable records in the previous complete calendar months.

    IDs keep their original type. Explicit include overrides can reinstate soft
    one-off suggestions; received interest, scholarships, transfers and partial
    months remain excluded. Government income remains ordinary model activity.
    """
    as_of = _date(as_of)
    return [{**{key: row[key] for key in ('id', 'date', 'flow', 'bucket', 'amount', 'description', 'default_include', 'reason')},
             'editable': row['_editable']}
            for row in _review(_records(list(transactions)), as_of, history_months)]


def _validate(assumptions, ratios, simulations, seed):
    if not isinstance(assumptions, ForecastAssumptions):
        raise ValueError('Use ForecastAssumptions to specify the forecast inputs.')
    as_of = _date(assumptions.as_of)
    _window(as_of, assumptions.history_months)
    if (not isinstance(assumptions.horizon_months, int)
            or isinstance(assumptions.horizon_months, bool)
            or assumptions.horizon_months not in (1, 3)):
        raise ValueError('Forecast horizon must be 1 or 3 months.')
    if _shift(as_of, assumptions.horizon_months) is None:
        raise ValueError('As-of date is too late for the selected forecast horizon.')
    if not isinstance(simulations, int) or isinstance(simulations, bool) or not 1 <= simulations <= 100000:
        raise ValueError('Simulations must be an integer from 1 to 100000.')
    if not isinstance(seed, int) or isinstance(seed, bool):
        raise ValueError('Seed must be an integer for reproducible scenarios.')
    if not isinstance(assumptions.buckets, dict) or set(assumptions.buckets) - set(TARGET_BUCKETS):
        raise ValueError('Bucket assumptions support only Living and Self-Inv.')
    if set(assumptions.included_ids) & set(assumptions.excluded_ids):
        raise ValueError('A transaction cannot be both included and excluded from training.')
    for month in assumptions.excluded_months:
        if not isinstance(month, str) or not re.fullmatch(r'\d{4}-\d{2}', month):
            raise ValueError('Excluded months must use YYYY-MM.')
        try:
            date.fromisoformat(month + '-01')
        except ValueError:
            raise ValueError('Excluded months must be valid calendar months.') from None
    settings = {}
    for key in TARGET_BUCKETS:
        value = assumptions.buckets.get(key, BucketAssumptions())
        if not isinstance(value, BucketAssumptions):
            raise ValueError(f'{key} settings must use BucketAssumptions.')
        settings[key] = {name: _number(getattr(value, name), f'{key} {name}', optional=name in ('monthly_spending', 'opening_balance'),
                                      minimum=-100 if name == 'spending_pct' else None if name == 'opening_balance' else 0)
                         for name in BucketAssumptions.__dataclass_fields__}
    settings['income_pct'] = _number(assumptions.income_pct, 'Income change', minimum=-100)
    settings['monthly_income'] = _number(assumptions.monthly_income, 'Monthly income', optional=True)
    settings['extra_split_income'] = _number(assumptions.extra_split_income, 'Extra split income')
    weights = dict.fromkeys(_ALL_BUCKETS, 0.0)
    for key, value in (ratios or {}).items():
        key = _key(key)
        if key not in weights:
            raise ValueError('Income allocation ratios may contain only the four budget buckets.')
        weights[key] = _number(value, f'{key} income ratio')
    total = sum(weights.values())
    weights = {key: value / total if total else 0.25 for key, value in weights.items()}
    return as_of, settings, weights


def _select(records, as_of, history_months, assumptions):
    known = [record for record in records if record['date'] <= as_of]
    observed = {_month(record['date']) for record in known}
    first = min((record['date'] for record in known), default=None)
    partial = _month(first) if first is not None and first.day != 1 else None
    requested = _window(as_of, history_months)
    months = [month for month in requested
              if month in observed and month != partial and month not in assumptions.excluded_months]
    review = _review(records, as_of, history_months)
    selected = [row for row in review if _month(row['date']) in months
                and row['id'] not in assumptions.excluded_ids
                and (row['default_include'] or (row['_editable'] and row['id'] in assumptions.included_ids))]
    return months, selected, [month for month in requested if month not in observed], partial


def _empty_vector():
    return dict.fromkeys(_VECTOR_KEYS, 0.0)


def _vector_add(vector, record, amount, ratios):
    if record['flow'] == 'Income':
        vector['income'] += amount
        for bucket in TARGET_BUCKETS:
            if record['bucket'] == 'Split':
                vector['income_' + bucket] += amount * ratios[bucket]
            elif record['bucket'] == bucket:
                vector['income_' + bucket] += amount
    elif record['bucket'] in TARGET_BUCKETS:
        vector[record['bucket']] += amount


def _weights(months):
    if not months:
        return []
    newest = date.fromisoformat(months[-1] + '-01')
    return [0.5 ** (((newest.year - int(month[:4])) * 12 + newest.month - int(month[5:])) / 3)
            for month in months]


def _mean(values, weights):
    return sum(value * weight for value, weight in zip(values, weights)) / sum(weights) if weights else 0.0


def _fit(records, months, ratios):
    monthly = {month: _empty_vector() for month in months}
    groups = defaultdict(list)
    for record in records:
        month = _month(record['date'])
        if month not in monthly:
            continue
        _vector_add(monthly[month], record, record['amount'], ratios)
        if record['source_key']:
            groups[(record['flow'], record['bucket'], record['source_key'])].append(record)
    residual = {month: dict(vector) for month, vector in monthly.items()}
    fixed = _empty_vector()
    components = []
    for (flow, bucket, source), group in groups.items():
        totals = defaultdict(float)
        for record in group:
            totals[_month(record['date'])] += record['amount']
        active = months[months.index(min(totals)):]
        values = [totals[month] for month in active]
        if len(active) < 3 or min(values) <= 0:
            continue
        average = sum(values) / len(values)
        if (max(values) - min(values)) / average > 0.25:
            continue
        estimate = _mean(values, _weights(active))
        sample = group[0]
        _vector_add(fixed, sample, estimate, ratios)
        # Keep each month's signed deviation from the recurring baseline. Even
        # a stable subscription can vary with exchange rates or price changes;
        # stable groceries must not become an artificially exact prediction.
        for month in active:
            _vector_add(residual[month], sample, -estimate, ratios)
        components.append({'flow': flow, 'bucket': bucket, 'description': source,
                           'monthly_amount': _money(estimate), 'months': list(active),
                           'reason': f'Recorded in {len(active)} consecutive observed months; monthly total spread is at most 25% of its mean. Observed monthly deviations remain in scenarios.'})
    # Signed deviations are intentional. Clamp only the recombined amount to
    # remove a possible floating point remainder below zero.
    vectors = [{key: max(0.0, fixed[key] + residual[month][key]) for key in _VECTOR_KEYS} for month in months]
    weights = _weights(months)
    baseline = {key: _mean([vector[key] for vector in vectors], weights) for key in _VECTOR_KEYS}
    return {'vectors': vectors, 'weights': weights, 'baseline': baseline,
            'fixed': fixed, 'components': components, 'monthly': monthly}


def _range(values):
    values = sorted(values)
    def quantile(probability):
        position = (len(values) - 1) * probability
        lower = int(position)
        upper = min(lower + 1, len(values) - 1)
        return _money(values[lower] + (values[upper] - values[lower]) * (position - lower))
    return {'low': quantile(0.1), 'median': quantile(0.5), 'high': quantile(0.9)}


def _backtest(records, months, ratios, assumptions):
    errors = {'weighted': [], 'last_month': [], 'mean': []}
    for month in months[3:]:
        cutoff = date.fromisoformat(month + '-01') - timedelta(days=1)
        # Use the target month's calendar window while withholding every target
        # record. The previous month is complete at this forecasting cutoff.
        training_records = [record for record in records if record['date'] <= cutoff]
        training, selected, _, _ = _select(training_records, date.fromisoformat(month + '-01'), 3, assumptions)
        if len(training) < 3:
            continue
        fitted = _fit(selected, training, ratios)
        next_start = _shift(cutoff, 1)
        next_end = next_start.replace(day=calendar.monthrange(next_start.year, next_start.month)[1])
        # Review is re-evaluated at each cutoff: future source changes never
        # influence earlier recurring-component detection.
        scoring_date = _shift(next_end, 1)
        if scoring_date is None:
            continue
        _, scored, _, _ = _select(records, scoring_date, 3, assumptions)
        observed = sum(record['amount'] for record in scored
                       if _month(record['date']) == month and record['flow'] == 'Outflow'
                       and record['bucket'] in TARGET_BUCKETS)
        totals = [sum(fitted['monthly'][value][bucket] for bucket in TARGET_BUCKETS) for value in training]
        predictions = {'weighted': sum(fitted['baseline'][bucket] for bucket in TARGET_BUCKETS),
                       'last_month': totals[-1], 'mean': sum(totals) / len(totals)}
        for method, prediction in predictions.items():
            errors[method].append(abs(observed - prediction))
    return {'validation_count': len(errors['weighted']),
            'weighted_mae': _money(sum(errors['weighted']) / len(errors['weighted'])) if errors['weighted'] else None,
            'last_month_mae': _money(sum(errors['last_month']) / len(errors['last_month'])) if errors['last_month'] else None,
            'mean_mae': _money(sum(errors['mean']) / len(errors['mean'])) if errors['mean'] else None,
            'metric': 'One-step absolute error in combined Living and Self-improvement monthly spending; baseline only.'}


def forecast(transactions, ratios, assumptions, *, simulations=5000, seed=1729):
    """Simulate the next one or three calendar months and ending balances.

    Whole monthly income/spending vectors are sampled with a three-month
    recency half-life. Stable recurring groups supply a baseline; their monthly
    deviations and other fluctuations are kept without winsorizing. Bridge and
    target-month vectors use independent draws; within-month correlations are
    preserved. Period totals and combined bucket ranges use joint samples.
    Monthly overrides replace the entire corresponding model value; percentage
    adjustments apply only when an override is absent. Monthly overrides repeat
    each target month; extras apply once across the selected period. Opening
    overrides may be negative, unlike spending/income inputs.
    """
    as_of, settings, ratio_weights = _validate(assumptions, ratios, simulations, seed)
    transactions = list(transactions)
    records = _records(transactions)
    months, selected, missing, partial = _select(records, as_of, assumptions.history_months, assumptions)
    manual = len(months) < 3
    if manual and (settings['monthly_income'] is None or any(settings[key]['monthly_spending'] is None for key in TARGET_BUCKETS)):
        raise ValueError('At least 3 complete observed months are required. Select a longer history, or enter monthly income and monthly spending for both Living and Self-Inv to use manual mode.')
    fitted = _fit(selected, months, ratio_weights)
    warnings = ['P10–P90 is a model scenario range, not a calibrated probability guarantee; future outcomes may fall outside it.',
                'Remaining current-month activity is approximated by remaining days / calendar days; bill due dates and within-month liquidity are not modeled.',
                'Only Living and Self-improvement spending is forecast; ordinary income still uses the current four-bucket ratios.']
    if assumptions.horizon_months == 3:
        warnings.append('Three-month scenarios draw each month independently from the same history. Persistent trends, seasonal changes and correlations between months are not estimated; longer-horizon ranges may understate these risks.')
    if len(months) < 12:
        warnings.append(f'Only {len(months)} complete observed months are available; seasonality and rare events are not reliably estimated.')
    if missing:
        warnings.append('Months with no ledger records were treated as missing, not zero spending: ' + ', '.join(missing) + '.')
    if partial in _window(as_of, assumptions.history_months):
        warnings.append(f'The initial partial month {partial} was excluded from training.')
    future_count = sum(record['date'] > as_of for record in records)
    if future_count:
        warnings.append(f'{future_count} future-dated records were excluded from balances and training; enter planned forecast-period amounts explicitly.')
    if manual:
        warnings.append('Manual mode: monthly overrides repeat for each forecast month. The bridge uses the available historical mean, or zero when history is absent; set an opening balance if needed.')
    known = [record for record in records if record['date'] <= as_of]
    for component in fitted['components']:
        recent = [record for record in known if _month(record['date']) == _month(as_of)
                  and record['source_key'] == component['description'] and record['flow'] == component['flow']
                  and record['bucket'] == component['bucket']]
        if component['flow'] == 'Outflow' and any(record['amount'] > component['monthly_amount'] * 1.5 for record in recent):
            warnings.append(f"{component['description']}: a current-month charge differs materially from the historical recurring amount; review a possible plan or price change and use a spending override if appropriate.")
    next_start = _shift(as_of, 1)
    last_month = _shift(as_of, assumptions.horizon_months)
    next_end = last_month.replace(day=calendar.monthrange(last_month.year, last_month.month)[1])
    current = {row['bucket']: row['available'] for row in budget_balances(transactions, date.min, as_of, ratios)}
    month_days = calendar.monthrange(as_of.year, as_of.month)[1]
    remaining_fraction = (month_days - as_of.day) / month_days
    rng = random.Random(seed)
    vectors = fitted['vectors'] or [_empty_vector()]
    # Keep bridge and first-month draws unchanged when the horizon changes.
    # This also preserves the original one-month forecast's seeded scenarios.
    indices = rng.choices(range(len(vectors)), weights=fitted['weights'] or [1.0], k=simulations * 2)
    additional_indices = rng.choices(range(len(vectors)), weights=fitted['weights'] or [1.0],
                                    k=simulations * (assumptions.horizon_months - 1))
    metrics = ('income', 'spending', 'opening', 'available', 'net')
    samples = {bucket: {key: [] for key in metrics} for bucket in TARGET_BUCKETS}
    combined = {key: [] for key in metrics}
    incomes = []
    for iteration in range(simulations):
        bridge = fitted['baseline'] if manual else vectors[indices[iteration * 2]]
        period = {bucket: {'income': 0.0, 'spending': 0.0} for bucket in TARGET_BUCKETS}
        gross_income = 0.0
        for month_index in range(assumptions.horizon_months):
            index = (indices[iteration * 2 + 1] if month_index == 0
                     else additional_indices[iteration * (assumptions.horizon_months - 1) + month_index - 1])
            scenario = fitted['baseline'] if manual else vectors[index]
            base_income = (settings['monthly_income'] if settings['monthly_income'] is not None
                           else scenario['income'] * (1 + settings['income_pct'] / 100))
            gross_income += base_income
            for bucket in TARGET_BUCKETS:
                choice = settings[bucket]
                allocated = (base_income * ratio_weights[bucket] if settings['monthly_income'] is not None
                             else scenario['income_' + bucket] * (1 + settings['income_pct'] / 100))
                spending = (choice['monthly_spending'] if choice['monthly_spending'] is not None
                            else scenario[bucket] * (1 + choice['spending_pct'] / 100))
                period[bucket]['income'] += allocated
                period[bucket]['spending'] += spending
        # Extras describe one-off changes for the whole selected period. Neither
        # the current-month bridge nor additional target months repeat them.
        incomes.append(gross_income + settings['extra_split_income']
                       + sum(settings[key]['extra_income'] for key in TARGET_BUCKETS))
        for bucket in TARGET_BUCKETS:
            choice = settings[bucket]
            opening = choice['opening_balance']
            if opening is None:
                opening = current.get(bucket, 0.0) + remaining_fraction * (bridge['income_' + bucket] - bridge[bucket])
            income = period[bucket]['income'] + settings['extra_split_income'] * ratio_weights[bucket] + choice['extra_income']
            spending = period[bucket]['spending'] + choice['extra_spending']
            values = {'income': income, 'spending': spending, 'opening': opening,
                      'net': income - spending, 'available': opening + income - spending}
            for key in metrics:
                samples[bucket][key].append(values[key])
        for key in metrics:
            combined[key].append(sum(samples[bucket][key][-1] for bucket in TARGET_BUCKETS))
    rows = []
    for bucket in TARGET_BUCKETS:
        choice, values = settings[bucket], samples[bucket]
        ranges = {key: _range(amounts) for key, amounts in values.items()}
        expected = {key: _money(math.fsum(amounts) / simulations) for key, amounts in values.items()}
        # Reconcile rounded expectations so the displayed cent amounts add up.
        expected['net'] = _money(expected['income'] - expected['spending'])
        expected['available'] = _money(expected['opening'] + expected['net'])
        rows.append({'bucket': bucket, 'current_available': _money(current.get(bucket, 0.0)), **ranges,
                     **{'expected_' + key: value for key, value in expected.items()},
                     'conservative_surplus': _money(ranges['available']['low'] - _money(choice['reserve'])),
                     'shortfall_risk': sum(_money(value) < _money(choice['reserve']) for value in values['available']) / simulations,
                     'fixed_spending': (None if choice['monthly_spending'] is not None
                                        else _money(fitted['fixed'][bucket] * (1 + choice['spending_pct'] / 100)))})
    summary = {key: {**_range(values), 'expected': _money(sum(row['expected_' + key] for row in rows))}
               for key, values in combined.items()}
    diagnostics = _backtest(records, months, ratio_weights, assumptions)
    diagnostics.update({'simulations': simulations, 'seed': seed, 'fixed_components': fitted['components'],
                        'manual_mode': manual, 'remaining_month_fraction': remaining_fraction,
                        'horizon_months': assumptions.horizon_months,
                        'sampling': 'Independent monthly draws; income and target-bucket spending remain paired within each month. Period and combined-bucket ranges are computed from accumulated joint scenarios.'})
    if diagnostics['validation_count'] < 12:
        warnings.append(f"Rolling comparison has only {diagnostics['validation_count']} held-out months; it cannot establish interval coverage or a dependable winning method.")
    return {'as_of': as_of, 'target_start': next_start, 'target_end': next_end, 'months': months,
            'horizon_months': assumptions.horizon_months, 'summary': summary,
            'rows': rows, 'income': _range(incomes), 'expected_income': _money(math.fsum(incomes) / simulations), 'warnings': warnings,
            'method': 'Recurring components + whole-month empirical scenarios, with a 3-month recency half-life; P10/median/P90.',
            'diagnostics': diagnostics, 'review': review_history(transactions, as_of, assumptions.history_months)}
