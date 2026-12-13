# Model monitoring

FastAPI exports Prometheus latency, throughput, errors and process runtime metrics. The scrape endpoint needs a monitoring principal. The compose monitoring profile provides a Prometheus scrape configuration, alerting rules and a provisioned Grafana dashboard.

Airflow executes a historical window comparison and a labeled injected-shift replay. Drift reports include PSI, Kolmogorov–Smirnov statistic and p-value, Wasserstein distance, Jensen–Shannon divergence and missing-rate change. Insufficient samples yield an explicit status. Evidently produces an HTML report. Historical residuals are computed from available observations. An input drift signal is recorded separately from predictive performance.
