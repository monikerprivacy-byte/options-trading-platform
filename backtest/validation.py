import math
from typing import Dict, List, Optional

import numpy as np
from scipy import stats


def deflated_sharpe_ratio(returns: List[float], num_trials: int = 1) -> Dict:
    if len(returns) < 2:
        return {"dsr": 0, "sharpe": 0, "passed": False, "reason": "insufficient_data"}

    r = np.array(returns)
    sr = r.mean() / r.std() if r.std() > 1e-10 else 0
    n = len(r)
    skew = pd_skew(r)
    kurt = pd_kurtosis(r)

    variance_sr = 1 + 0.5 * sr * skew - 0.25 * (kurt - 1) * sr ** 2
    variance_sr = max(variance_sr / (n - 1), 1e-10)
    se_sr = math.sqrt(variance_sr)

    max_e_sr = _max_expected_sharpe(num_trials, n)
    dsr = stats.norm.cdf((sr - max_e_sr) / se_sr) if se_sr > 1e-10 else 0.5
    min_tradeable_sr = max_e_sr + 1.96 * se_sr

    return {
        "sharpe": round(sr, 4),
        "dsr": round(dsr, 4),
        "dsr_passed": dsr >= 0.90,
        "min_tradeable_sr": round(min_tradeable_sr, 4),
        "num_trials": num_trials,
    }


def _max_expected_sharpe(num_trials: int, n: int) -> float:
    if num_trials <= 1 or n < 2:
        return 0
    gamma = np.euler_gamma
    z = (1 - gamma) * stats.norm.ppf(1 - 1.0 / num_trials) + gamma * stats.norm.ppf(
        1 - 1.0 / num_trials * math.exp(-1)
    )
    e_max = z * (1 - gamma) / math.sqrt(n - 1)
    return e_max


def minimum_track_record_length(returns: List[float],
                                alpha: float = 0.05,
                                num_trials: int = 1) -> Dict:
    if len(returns) < 2:
        return {"min_trl": float("inf"), "passed": False}

    r = np.array(returns)
    sr = r.mean() / r.std() if r.std() > 1e-10 else 0
    if sr <= 0:
        return {"min_trl": float("inf"), "passed": False}

    z_alpha = stats.norm.ppf(1 - alpha / (2 * num_trials))
    min_n = ((z_alpha / sr) ** 2) * (1 + 2 * num_trials / len(returns))
    min_n = int(math.ceil(min_n))
    return {
        "min_trl": min_n,
        "current_n": len(returns),
        "passed": len(returns) >= min_n,
    }


def probability_backtest_overfitting(is_returns: List[List[float]],
                                     oos_returns: List[List[float]]) -> Dict:
    if len(is_returns) != len(oos_returns) or len(is_returns) < 2:
        return {"pbo": 0.5, "passed": False, "rank_ratio": 0}

    n_configs = len(is_returns)

    is_sr = np.array([_calc_sr(r) for r in is_returns])
    oos_sr = np.array([_calc_sr(r) for r in oos_returns])

    is_rank = n_configs - stats.rankdata(is_sr) + 1
    oos_rank = n_configs - stats.rankdata(oos_sr) + 1

    sorted_idx = np.argsort(is_sr)[::-1]
    rank_ratio = is_rank[sorted_idx] / n_configs
    pbo = np.mean(rank_ratio > 0.5)

    return {
        "pbo": round(pbo, 4),
        "pbo_passed": pbo <= 0.30,
        "rank_ratio": round(np.mean(rank_ratio), 4),
        "n_configs": n_configs,
    }


def combinatorial_purged_cv(returns: List[float],
                            n_splits: int = 5,
                            embargo: int = 10) -> Dict:
    n = len(returns)
    if n < n_splits + embargo:
        return {"cpcv_sharpe": 0, "cpcv_std": 0, "passed": False}

    indices = np.arange(n)
    np.random.seed(42)
    np.random.shuffle(indices)
    folds = np.array_split(indices, n_splits)

    oos_sharpes = []
    for test_fold in folds:
        train_mask = np.ones(n, dtype=bool)
        train_mask[test_fold] = False
        for i in test_fold:
            train_mask[max(0, i - embargo):i] = False
            train_mask[i + 1:min(n, i + embargo + 1)] = False
        train_idx = np.where(train_mask)[0]
        if len(train_idx) < 20 or len(test_fold) < 5:
            continue
        train_sr = _calc_sr([returns[i] for i in train_idx])
        _ = train_sr
        oos_sr = _calc_sr([returns[i] for i in test_fold])
        oos_sharpes.append(oos_sr)

    if len(oos_sharpes) < 2:
        return {"cpcv_sharpe": 0, "cpcv_std": 0, "passed": False}

    return {
        "cpcv_sharpe": round(np.mean(oos_sharpes), 4),
        "cpcv_std": round(np.std(oos_sharpes), 4),
        "cpcv_passed": np.mean(oos_sharpes) > 0,
        "n_folds": len(oos_sharpes),
    }


def _calc_sr(returns: List[float]) -> float:
    r = np.array(returns)
    if len(r) < 2 or r.std() < 1e-10:
        return 0
    return r.mean() / r.std()


def pd_skew(x: np.ndarray) -> float:
    n = len(x)
    if n < 3:
        return 0
    m2 = np.var(x, ddof=1)
    if m2 < 1e-10:
        return 0
    m3 = np.sum((x - x.mean()) ** 3) / (n - 1)
    return m3 / (m2 ** 1.5) * math.sqrt(n * (n - 1)) / (n - 2)


def pd_kurtosis(x: np.ndarray) -> float:
    n = len(x)
    if n < 4:
        return 0
    m2 = np.var(x, ddof=1)
    if m2 < 1e-10:
        return 0
    m4 = np.sum((x - x.mean()) ** 4) / (n - 1)
    kurt = m4 / (m2 ** 2)
    return kurt * (n + 1) * (n - 1) / ((n - 2) * (n - 3)) - 3 * (n - 1) ** 2 / ((n - 2) * (n - 3))


def validate_strategy(returns: List[float],
                      num_trials: int = 50,
                      alpha: float = 0.05) -> Dict:
    dsr = deflated_sharpe_ratio(returns, num_trials)
    mintrl = minimum_track_record_length(returns, alpha, num_trials)
    cpcv = combinatorial_purged_cv(returns)
    return {
        "num_trials": num_trials,
        "deflated_sharpe": dsr,
        "min_track_record": mintrl,
        "cpcv": cpcv,
        "overall_passed": dsr.get("dsr_passed", False)
                         and mintrl.get("passed", False)
                         and cpcv.get("cpcv_passed", False),
    }
