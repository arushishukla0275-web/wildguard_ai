"""Lightweight residual-ML risk scorer used by the Flask app (UI unchanged).
Final model = Platt-calibrated WildGuard formula (prior) + small gradient-boosting model that
learns the residual. If the model file is missing or the point is outside the training area,
score() returns None and the app keeps using the original formula."""
import os, math, datetime as dt
import numpy as np
from sklearn.base import BaseEstimator, ClassifierMixin
from sklearn.linear_model import LogisticRegression

FEATS = ["temp", "rh", "wind", "doy_sin", "doy_cos", "lat", "lon", "fti"]
FTI_COL = FEATS.index("fti")
MODEL_PATH = os.environ.get("WILDGUARD_MODEL", os.path.join(os.path.dirname(os.path.abspath(__file__)), "best_model.joblib"))


class FormulaPrior(BaseEstimator, ClassifierMixin):
    """P(fire | FTI): the original formula turned into a calibrated probability."""
    def __init__(self, col=FTI_COL):
        self.col = col
    def fit(self, X, y, sample_weight=None):
        z = np.log1p(np.clip(np.asarray(X, dtype=float)[:, self.col], 0, None)).reshape(-1, 1)
        self.lr_ = LogisticRegression(C=1e6, max_iter=1000).fit(z, y, sample_weight=sample_weight)
        self.classes_ = np.array([0, 1]); return self
    def predict_proba(self, X):
        return self.lr_.predict_proba(np.log1p(np.clip(np.asarray(X, dtype=float)[:, self.col], 0, None)).reshape(-1, 1))
    def predict(self, X):
        return (self.predict_proba(X)[:, 1] > 0.5).astype(int)


def features(lat, lon, temp, rh, wind, date=None):
    date = date or dt.date.today(); doy = date.timetuple().tm_yday
    fti = max(temp * wind / max(rh, 1.0), 0.0)
    return [temp, rh, wind, math.sin(2 * math.pi * doy / 365.25), math.cos(2 * math.pi * doy / 365.25), lat, lon, fti]


_bundle = None
def _load():
    global _bundle
    if _bundle is None:
        try:
            import joblib; _bundle = joblib.load(MODEL_PATH)
        except Exception:
            _bundle = False
    return _bundle


def score(lat, lon, temp, humidity, wind_speed, date=None):
    """Returns dict(prob, percentile, risk_level, threat_percentage, model) or None (-> use formula)."""
    b = _load()
    if not b: return None
    try:
        w, s, e, n = b["meta"]["bbox"]
        if not (w <= lon <= e and s <= lat <= n): return None
        x = np.array([features(lat, lon, temp, humidity, wind_speed, date)])
        p = float(b["model"].predict_proba(x)[0, 1])
        pct = float(np.searchsorted(b["percentiles"], p) / (len(b["percentiles"]) - 1) * 100)
        pct = min(100.0, max(0.0, pct))
        c = b["cuts"]  # percentile cut-offs for MODERATE / HIGH / EXTREME
        level = "EXTREME" if pct >= c[2] else "HIGH" if pct >= c[1] else "MODERATE" if pct >= c[0] else "LOW"
        return {"prob": round(p, 4), "percentile": round(pct, 1), "risk_level": level,
                "threat_percentage": round(pct, 1), "model": b["name"]}
    except Exception:
        return None
