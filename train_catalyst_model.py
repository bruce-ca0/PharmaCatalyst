"""Train and evaluate catalyst-return models on chronological splits."""

import argparse
import json
from pathlib import Path

import numpy as np
import pandas as pd
from xgboost import XGBRegressor


def error_scores(actual, prediction):
    error = actual - prediction
    return {
        'mae_pp': float(np.mean(abs(error))),
        'rmse_pp': float(np.sqrt(np.mean(error ** 2))),
    }


def scores(actual, prediction):
    return {
        **error_scores(actual, prediction),
        'direction_accuracy': float(np.mean((actual > 0) == (prediction > 0))),
    }


def split_rows(data, target, cohort):
    parts = tuple(
        data.loc[data['split'].eq(split)].dropna(subset=[target])
        for split in ('train', 'validation', 'test')
    )
    if any(part.empty for part in parts):
        raise ValueError(f'{cohort} needs labeled rows in each chronological split.')
    return parts


def fit_model(train_rows, validation, features, target):
    candidates = []
    for depth in (1, 2, 3):
        model = XGBRegressor(
            objective='reg:absoluteerror', eval_metric='mae', tree_method='hist',
            max_depth=depth, learning_rate=0.03, min_child_weight=5,
            reg_lambda=5, n_estimators=400, early_stopping_rounds=30,
            random_state=42, n_jobs=2,
        )
        model.fit(train_rows[features], train_rows[target],
                  eval_set=[(validation[features], validation[target])], verbose=False)
        candidates.append(model)
    return min(candidates, key=lambda candidate: candidate.best_score)


def train(data, features, target, cohort, output):
    train_rows, validation, test = split_rows(data, target, cohort)
    model = fit_model(train_rows, validation, features, target)
    predicted = model.predict(test[features])
    actual = test[target].to_numpy()
    median = float(train_rows[target].median())
    name = f'{cohort}_{"relative" if "minus_xbi" in target else "raw"}'
    model.save_model(output / f'{name}.json')
    predictions = test[['event_id', 'ticker', 'event_date', 'date_basis', target]].copy()
    predictions['predicted_return'] = predicted
    predictions.to_csv(output / f'{name}_test_predictions.csv', index=False)
    return {
        'target': target, 'train_rows': len(train_rows), 'validation_rows': len(validation),
        'test_rows': len(test), 'max_depth': model.max_depth, 'trees_used': model.best_iteration + 1,
        'validation_mae_pp': model.best_score,
        'xgboost': scores(actual, predicted),
        'zero_return': scores(actual, np.zeros(len(test))),
        'train_median': scores(actual, np.full(len(test), median)),
    }


def paired_mae_interval(event_dates, error_difference):
    """Resample calendar months to keep nearby test events together."""
    monthly = pd.DataFrame({'month': event_dates.str[:7], 'difference': error_difference})
    blocks = monthly.groupby('month')['difference'].agg(['sum', 'size'])
    if len(blocks) < 2:
        return None
    total = blocks['sum'].to_numpy()
    count = blocks['size'].to_numpy()
    rng = np.random.default_rng(42)
    sample = rng.integers(len(blocks), size=(5000, len(blocks)))
    differences = total[sample].sum(axis=1) / count[sample].sum(axis=1)
    return np.percentile(differences, [2.5, 97.5]).tolist()


def train_magnitude(data, features, output):
    signed_target = 'target_stock_through_post_1close_pct'
    target = 'absolute_stock_return_pct'
    volatility = 'pre_stock_volatility_20s_annualized_pct'
    cohort = 'issuer_disclosures'
    rows = data.loc[data['date_basis'].eq('issuer_public_disclosure')].copy()
    rows[target] = rows[signed_target].abs()
    train_rows, validation, test = split_rows(rows, target, cohort)
    model = fit_model(train_rows, validation, features, target)
    actual = test[target].to_numpy()
    predicted = np.maximum(0, model.predict(test[features]))
    median = float(train_rows[target].median())
    median_prediction = np.full(len(test), median)
    usable_volatility = train_rows[volatility].gt(0)
    scale = (train_rows.loc[usable_volatility, target] /
             train_rows.loc[usable_volatility, volatility]).median()
    calibrated = (test[volatility].where(test[volatility].gt(0)) * scale).fillna(median).to_numpy()
    difference = abs(actual - predicted) - abs(actual - median_prediction)
    rank_correlation = pd.Series(actual).rank().corr(pd.Series(predicted).rank())

    model.save_model(output / 'issuer_disclosures_magnitude.json')
    test[['event_id', 'ticker', 'event_date', signed_target, target]].assign(
        xgboost_predicted_magnitude_pct=predicted,
        historical_median_magnitude_pct=median_prediction,
        calibrated_volatility_magnitude_pct=calibrated,
    ).to_csv(output / 'issuer_disclosures_magnitude_test_predictions.csv', index=False)
    return {
        'cohort': cohort, 'target': target, 'signed_source_column': signed_target,
        'prediction_floor_pct': 0, 'features': features,
        'train_rows': len(train_rows), 'validation_rows': len(validation), 'test_rows': len(test),
        'training_median_magnitude_pct': median, 'test_median_magnitude_pct': float(np.median(actual)),
        'max_depth': model.max_depth, 'trees_used': model.best_iteration + 1,
        'validation_mae_pp': model.best_score,
        'xgboost': error_scores(actual, predicted),
        'historical_median': error_scores(actual, median_prediction),
        'calibrated_volatility': error_scores(actual, calibrated),
        'xgboost_rank_correlation': float(rank_correlation) if pd.notna(rank_correlation) else None,
        'xgboost_minus_historical_median_mae_pp': float(np.mean(difference)),
        'paired_month_bootstrap_95pct_interval_pp': paired_mae_interval(test['event_date'], difference),
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--dataset', type=Path, default=Path(
        'outputs/catalyst-research-2010-2025/catalyst_events_2010_2025.csv'))
    parser.add_argument('--output', type=Path)
    parser.add_argument('--magnitude', action='store_true', help='Model absolute moves for issuer disclosures.')
    args = parser.parse_args()
    data = pd.read_csv(args.dataset)
    if not data['event_id'].is_unique:
        raise ValueError('Event IDs must be unique.')
    features = [column for column in data if column.startswith('pre_')]
    output = args.output or Path('outputs/catalyst-xgboost-magnitude' if args.magnitude else 'outputs/catalyst-xgboost')
    output.mkdir(parents=True, exist_ok=True)
    if args.magnitude:
        report = train_magnitude(data, features, output)
        (output / 'metrics.json').write_text(json.dumps(report, indent=2) + '\n', encoding='utf-8')
        return
    targets = ('target_stock_through_post_1close_pct', 'target_stock_minus_xbi_through_post_1close_pp')
    results = {}
    for cohort, rows in (
        ('all_events', data),
        ('issuer_disclosures', data.loc[data['date_basis'].eq('issuer_public_disclosure')]),
    ):
        results[cohort] = {target: train(rows, features, target, cohort, output) for target in targets}
    report = {'features': features, 'results': results}
    (output / 'metrics.json').write_text(json.dumps(report, indent=2) + '\n', encoding='utf-8')


if __name__ == '__main__':
    main()
