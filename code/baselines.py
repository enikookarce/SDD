"""
Baseline classifiers for SDD simulation.
Implements Random Forest, SVM, and MLP baselines matching the paper's configuration.
"""

import numpy as np
import time
import pickle
from pathlib import Path
from typing import Dict, Any, Tuple, List, Optional
from sklearn.ensemble import RandomForestClassifier
from sklearn.svm import SVC
from sklearn.neural_network import MLPClassifier
from sklearn.model_selection import GridSearchCV, cross_val_score
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import StandardScaler
import joblib

from config import BASELINE_CONFIGS, MODEL_DIR, CACHE_DIR


def create_rf_model(config: Dict = None) -> RandomForestClassifier:
    """Create Random Forest classifier with paper's configuration."""
    cfg = config or BASELINE_CONFIGS["RF"]
    return RandomForestClassifier(**cfg)


def create_svm_model(config: Dict = None) -> SVC:
    """Create SVM classifier with paper's configuration."""
    cfg = config or BASELINE_CONFIGS["SVM"]
    return SVC(**cfg)


def create_mlp_model(config: Dict = None) -> MLPClassifier:
    """Create MLP classifier with paper's configuration."""
    cfg = config or BASELINE_CONFIGS["MLP"]
    return MLPClassifier(**cfg)


def create_all_baselines(configs: Dict = None) -> Dict[str, Any]:
    """Create all baseline models."""
    configs = configs or BASELINE_CONFIGS
    return {
        "RF": create_rf_model(configs.get("RF")),
        "SVM": create_svm_model(configs.get("SVM")),
        "MLP": create_mlp_model(configs.get("MLP")),
    }


def train_baseline(model, X_train: np.ndarray, y_train: np.ndarray,
                   X_val: np.ndarray = None, y_val: np.ndarray = None) -> Any:
    """Train a baseline model."""
    start = time.time()
    model.fit(X_train, y_train)
    train_time = time.time() - start
    return model, train_time


def evaluate_baseline(model, X_test: np.ndarray, y_test: np.ndarray) -> Dict:
    """Evaluate a baseline model."""
    import time
    from sklearn.metrics import accuracy_score, precision_score, recall_score, f1_score, roc_auc_score
    
    # Inference time
    start = time.perf_counter()
    y_scores = model.predict_proba(X_test)[:, 1] if hasattr(model, "predict_proba") else model.decision_function(X_test)
    y_pred = model.predict(X_test)
    inference_time = (time.perf_counter() - start) / len(X_test)
    
    # Metrics
    from evaluate import compute_all_metrics
    metrics = compute_all_metrics(y_test, y_pred, y_scores)
    metrics["inference_time_ms"] = inference_time * 1000
    metrics["total_time_s"] = train_time if 'train_time' in locals() else 0
    
    return metrics


def run_baseline_experiment(X_train: np.ndarray, y_train: np.ndarray,
                            X_val: np.ndarray, y_val: np.ndarray,
                            X_test: np.ndarray, y_test: np.ndarray,
                            model_name: str = "RF",
                            config: Dict = None) -> Dict:
    """
    Run a complete baseline experiment (train + evaluate).
    """
    # Create model
    if model_name == "RF":
        model = create_rf_model(config)
    elif model_name == "SVM":
        model = create_svm_model(config)
    elif model_name == "MLP":
        model = create_mlp_model(config)
    else:
        raise ValueError(f"Unknown model: {model_name}")
    
    # Train
    train_start = time.time()
    model.fit(X_train, y_train)
    train_time = time.time() - train_start
    
    # Evaluate on test
    test_start = time.perf_counter()
    if hasattr(model, "predict_proba"):
        y_scores = model.predict_proba(X_test)[:, 1]
    else:
        y_scores = model.decision_function(X_test)
        # Convert to probabilities using sigmoid
        y_scores = 1 / (1 + np.exp(-y_scores))
    y_pred = model.predict(X_test)
    inference_time = (time.perf_counter() - test_start) / len(X_test)
    
    # Metrics
    from evaluate import compute_all_metrics
    metrics = compute_all_metrics(y_test, y_pred, y_scores)
    metrics["train_time_s"] = train_time
    metrics["inference_time_ms"] = inference_time * 1000
    metrics["model"] = model_name
    
    return metrics, model


def run_all_baselines(X_train: np.ndarray, y_train: np.ndarray,
                      X_val: np.ndarray, y_val: np.ndarray,
                      X_test: np.ndarray, y_test: np.ndarray,
                      configs: Dict = None) -> Dict[str, Dict]:
    """Run all baseline models and return results."""
    configs = configs or BASELINE_CONFIGS
    results = {}
    models = {}
    
    for name in ["RF", "SVM", "MLP"]:
        print(f"Training {name}...")
        metrics, model = run_baseline_experiment(
            X_train, y_train, X_val, y_val, X_test, y_test,
            model_name=name, config=configs.get(name)
        )
        results[name] = metrics
        models[name] = model
        
        # Save model
        model_path = MODEL_DIR / f"baseline_{name}.joblib"
        joblib.dump(model, model_path)
        print(f"  {name}: F1={metrics['f1']:.4f}, AUC={metrics['auc_roc']:.4f}, "
              f"Train={metrics['train_time_s']:.1f}s, "
              f"Inference={metrics['inference_time_ms']:.2f}ms")
    
    return results, models


def hyperparameter_search(model_name: str, X_train: np.ndarray, y_train: np.ndarray,
                          param_grid: Dict, cv: int = 5) -> Tuple[Any, Dict]:
    """
    Perform hyperparameter search for a baseline model.
    (Future Work #6: Hyperparameter sensitivity)
    """
    if model_name == "RF":
        base_model = RandomForestClassifier(random_state=42, n_jobs=-1)
    elif model_name == "SVM":
        base_model = SVC(probability=True, random_state=42)
    elif model_name == "MLP":
        base_model = MLPClassifier(random_state=42, max_iter=500)
    else:
        raise ValueError(f"Unknown model: {model_name}")
    
    # Pipeline with scaling
    pipeline = Pipeline([
        ("scaler", StandardScaler()),
        ("model", base_model),
    ])
    
    # Adjust param grid for pipeline
    pipe_params = {f"model__{k}": v for k, v in param_grid.items()}
    
    grid_search = GridSearchCV(
        pipeline, pipe_params,
        cv=cv, scoring="f1", n_jobs=-1, verbose=1
    )
    
    grid_search.fit(X_train, y_train)
    
    return grid_search.best_estimator_, {
        "best_params": grid_search.best_params_,
        "best_score": grid_search.best_score_,
        "cv_results": grid_search.cv_results_,
    }


def ablation_study(X_train: np.ndarray, y_train: np.ndarray,
                   X_test: np.ndarray, y_test: np.ndarray,
                   feature_names: List[str]) -> Dict:
    """
    Perform ablation study on feature groups.
    (Future Work #2: Component ablation)
    """
    # Define feature groups
    feature_groups = {
        "structural": [i for i, n in enumerate(feature_names) 
                       if any(k in n for k in ["node_count", "edge_count", "degree", "density", "component"])],
        "cycles": [i for i, n in enumerate(feature_names) 
                   if "cycle" in n.lower()],
        "scc": [i for i, n in enumerate(feature_names) 
                if "scc" in n.lower()],
        "types": [i for i, n in enumerate(feature_names) 
                  if "type" in n.lower() and "ratio" in n.lower()],
        "rule_based": [i for i, n in enumerate(feature_names) 
                       if "applicable" in n.lower() or "rule" in n.lower()],
    }
    
    results = {}
    baseline_model = create_rf_model()
    
    # Full feature set
    baseline_model.fit(X_train, y_train)
    from evaluate import compute_all_metrics
    y_scores = baseline_model.predict_proba(X_test)[:, 1]
    y_pred = baseline_model.predict(X_test)
    full_metrics = compute_all_metrics(y_test, y_pred, y_scores)
    results["full"] = full_metrics
    
    # Each group alone
    for group_name, indices in feature_groups.items():
        if len(indices) == 0:
            continue
        X_tr_group = X_train[:, indices]
        X_te_group = X_test[:, indices]
        
        model = create_rf_model()
        model.fit(X_tr_group, y_train)
        y_scores = model.predict_proba(X_te_group)[:, 1]
        y_pred = model.predict(X_te_group)
        results[group_name] = compute_all_metrics(y_test, y_pred, y_scores)
    
    # All but one group
    all_indices = list(range(X_train.shape[1]))
    for group_name, indices in feature_groups.items():
        if len(indices) == 0:
            continue
        keep_indices = [i for i in all_indices if i not in indices]
        X_tr_group = X_train[:, keep_indices]
        X_te_group = X_test[:, keep_indices]
        
        model = create_rf_model()
        model.fit(X_tr_group, y_train)
        y_scores = model.predict_proba(X_te_group)[:, 1]
        y_pred = model.predict(X_te_group)
        results[f"without_{group_name}"] = compute_all_metrics(y_test, y_pred, y_scores)
    
    return results


if __name__ == "__main__":
    # Quick test
    from sklearn.datasets import make_classification
    from sklearn.model_selection import train_test_split
    
    X, y = make_classification(n_samples=1000, n_features=20, n_informative=10, 
                               n_redundant=5, random_state=42)
    X_train, X_test, y_train, y_test = train_test_split(X, y, test_size=0.3, random_state=42)
    X_train, X_val, y_train, y_val = train_test_split(X_train, y_train, test_size=0.2, random_state=42)
    
    results, models = run_all_baselines(X_train, y_train, X_val, y_val, X_test, y_test)
    
    for name, metrics in results.items():
        print(f"{name}: F1={metrics['f1']:.4f}, AUC={metrics['auc_roc']:.4f}")