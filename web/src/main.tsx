import { useEffect, useState } from 'react'
import { createRoot } from 'react-dom/client'
import { CartesianGrid, Line, LineChart, ResponsiveContainer, Tooltip, XAxis, YAxis } from 'recharts'
import './styles.css'

type Lang = 'en' | 'fr'
type Tab = 'overview' | 'runs' | 'registry' | 'monitoring' | 'playground' | 'architecture'
type Point = { month: string; actual: number; forecast: number; baseline: number }
type Observation = { month: string; latest: number; lag_1: number; lag_2: number; lag_3: number; lag_12: number }
type Model = {
  manifest: {
    model_version: number; model_id: string; artifact_sha256: string; dataset_version: string;
    mlflow_run_id: string; git_commit: string; feature_schema_version: string; training_timestamp: string
  };
  airflow_run_id: string;
  quality: { status: string; checks: { rows: number; first_month: string; last_month: string } };
  training: { training_rows: number; training_seconds: number; trials: {alpha: number; blend: number; validation_mae: number}[] };
  evaluation: {
    status: string; test_first: string; test_last: string; test_rows: number;
    metrics: Record<string, number>; gates: Record<string, boolean>;
    forecast_example: Observation; points: Point[]
  }
}
type Scenario = { concurrency: number; requests: number; errors: number; p50_ms: number; p95_ms: number; p99_ms: number; requests_per_second: number; within_targets: boolean }
type Drift = { feature_drift_detected: boolean; features: Record<string, { status: string; psi?: number; ks_statistic?: number; flagged: boolean }>; controlled_replay: { windows: number; detection_rate: number; false_positive_rate: number; samples_to_detection: number } }
type Evidence = {
  generated_at: string; git_commit: string; models: Model[]; route: { model_id: string; champion: number; generation: number };
  deployment: { rollback_ms: number; rollback_verified: boolean; challenger_ms: number; canary_distribution: Record<string, number>; decisions: { action: string; version: number; occurred_at: string }[] };
  monitoring: { injected_replay: Drift; historical: Drift };
  benchmark: { scenarios: Scenario[] };
  airflow_checks: { state: string; log: string; duration_seconds: number; sha256: string }[];
  services: Record<string, string>;
}
type Prediction = { month: string; forecast: number; model_version: number; artifact_sha256: string }

const translations = {
  en: {
    nav: ['Overview', 'Pipeline runs', 'Model registry', 'Monitoring', 'API playground', 'Architecture'],
    subtitle: 'A traceable ML lifecycle, from a versioned steel price index to governed inference.',
    label: 'Operations workspace', live: 'Inference live', readOnly: 'Public demo', data: 'Data source',
    date: 'Evidence captured', evidence: 'Download evidence', repository: 'Source repository',
    model: 'Active model', market: 'Steel mill price index', mae: 'Holdout MAE', wape: 'Holdout WAPE',
    baseline: 'Baseline', samples: 'Holdout months', latency: 'Local FastAPI p95', compare: 'Forecast evaluation',
    actual: 'Observed', predicted: 'Forecast', points: 'index points', runs: 'Recent Airflow jobs',
    succeeded: 'Succeeded', pipeline: 'Lifecycle', initial: 'Initial training', retrain: 'Retraining',
    monitoring: 'Monitoring', validated: 'Evaluation passed', champion: 'Champion', challenger: 'Challenger',
    actualData: 'Historical public data', evaluation: 'Evaluation window', captured: 'Recorded runs',
    observed: 'Historical window', injected: 'Controlled drift replay', detection: 'Detection rate',
    falseAlarm: 'False-positive rate', feature: 'Feature', status: 'Status', flagged: 'Flagged',
    stable: 'Within thresholds', load: 'Loopback HTTP benchmark', clients: 'Concurrency',
    request: 'Run forecast', useExample: 'Load recorded inputs', working: 'Scoring…',
    input: 'Latest observation month and historical index values', output: 'Forecast response',
    error: 'The service could not complete this request.', loading: 'Loading verified release evidence…',
    stage: 'Deployment history', signed: 'Artifact SHA-256', quality: 'Dataset quality',
    rollback: 'Rollback verified', service: 'Operating scope', public: 'Public inference and release evidence',
    local: 'Airflow, MLflow, FastAPI and monitoring validated locally', backlog: 'SteelPricing candidate exchange verified. Azure deployment pending',
    private: 'Administrative controls are available on the self-hosted API.',
  },
  fr: {
    nav: ['Vue d’ensemble', 'Exécutions', 'Registre des modèles', 'Surveillance', 'Essai de l’API', 'Architecture'],
    subtitle: 'Un cycle ML traçable, de l’indice sidérurgique versionné à l’inférence contrôlée.',
    label: 'Espace opérations', live: 'Inférence en ligne', readOnly: 'Démo publique', data: 'Source de données',
    date: 'Preuves enregistrées', evidence: 'Télécharger les preuves', repository: 'Dépôt source',
    model: 'Modèle actif', market: 'Indice des prix sidérurgiques', mae: 'MAE sur le test', wape: 'WAPE sur le test',
    baseline: 'Référence', samples: 'Mois évalués', latency: 'p95 FastAPI en local', compare: 'Évaluation des prévisions',
    actual: 'Observé', predicted: 'Prévu', points: 'points d’indice', runs: 'Exécutions Airflow récentes',
    succeeded: 'Réussi', pipeline: 'Cycle de vie', initial: 'Entraînement initial', retrain: 'Réentraînement',
    monitoring: 'Surveillance', validated: 'Évaluation validée', champion: 'Champion', challenger: 'Challenger',
    actualData: 'Données publiques historiques', evaluation: 'Période d’évaluation', captured: 'Exécutions enregistrées',
    observed: 'Fenêtre historique', injected: 'Rejeu avec dérive injectée', detection: 'Taux de détection',
    falseAlarm: 'Taux de faux positifs', feature: 'Variable', status: 'Statut', flagged: 'Dérive détectée',
    stable: 'Sous les seuils', load: 'Benchmark HTTP local', clients: 'Concurrence',
    request: 'Calculer la prévision', useExample: 'Charger les entrées enregistrées', working: 'Calcul en cours…',
    input: 'Dernier mois observé et valeurs historiques de l’indice', output: 'Réponse de prévision',
    error: 'Le service n’a pas pu traiter la requête.', loading: 'Chargement des preuves de la version…',
    stage: 'Historique des déploiements', signed: 'SHA-256 de l’artefact', quality: 'Qualité des données',
    rollback: 'Rollback vérifié', service: 'Périmètre vérifié', public: 'Inférence publique et preuves de version',
    local: 'Airflow, MLflow, FastAPI et monitoring validés en local', backlog: 'Échange des candidats SteelPricing vérifié. Déploiement Azure en attente',
    private: 'Les commandes d’administration sont disponibles sur l’API auto-hébergée.',
  },
} as const

const tabs: Tab[] = ['overview', 'runs', 'registry', 'monitoring', 'playground', 'architecture']
const symbols = ['▥', '⇶', '▤', '∿', '⌘', '◇']
const repository = 'https://github.com/Simo-Mesbahi/enterprise-mlops-control-platform'
const compact = (value: string) => value.slice(0, 12)

function format(value: number | undefined, lang: Lang, fraction = 2) {
  return typeof value === 'number' ? value.toLocaleString(lang, { maximumFractionDigits: fraction }) : '—'
}
function percent(value: number | undefined, lang: Lang) {
  return typeof value === 'number' ? format(100 * value, lang) + '%' : '—'
}
function date(value: string, lang: Lang) {
  return new Date(value).toLocaleDateString(lang, {timeZone: 'UTC', day: 'numeric', month: 'short', year: 'numeric'})
}
function Badge({ children, tone = 'green' }: { children: React.ReactNode; tone?: 'green' | 'amber' | 'neutral' }) {
  return <span className={'badge ' + tone}><i aria-hidden="true" />{children}</span>
}
function Metric({ label, value, detail }: { label: string; value: React.ReactNode; detail: string }) {
  return <div className="metric"><label>{label}</label><strong>{value}</strong><small>{detail}</small></div>
}

function App() {
  const [language, setLanguage] = useState<Lang>('en')
  const [tab, setTab] = useState<Tab>('overview')
  const [evidence, setEvidence] = useState<Evidence | null>(null)
  const [online, setOnline] = useState(false)
  const [error, setError] = useState(false)
  const [selectedVersion, setSelectedVersion] = useState<number>()
  const [driftKey, setDriftKey] = useState<'historical' | 'injected_replay'>('injected_replay')
  const [observation, setObservation] = useState<Observation>()
  const [prediction, setPrediction] = useState<Prediction>()
  const [inferenceError, setInferenceError] = useState(false)
  const [busy, setBusy] = useState(false)
  const copy = translations[language]
  useEffect(() => {
    const controller = new AbortController()
    void fetch('/evidence/release.json', { signal: controller.signal }).then(async (response) => {
      if (!response.ok) throw new Error('Evidence unavailable')
      const release: Evidence = await response.json()
      setEvidence(release)
      setSelectedVersion(release.route.champion)
      setObservation(release.models.find((item) => item.manifest.model_version === release.route.champion)?.evaluation.forecast_example)
    }).catch(() => { if (!controller.signal.aborted) setError(true) })
    void fetch('/healthz', { signal: controller.signal }).then((response) => setOnline(response.ok)).catch(() => {})
    const onHash = () => {
      const match = tabs.find((entry) => '#' + entry === window.location.hash)
      setTab(match ?? 'overview')
    }
    onHash()
    window.addEventListener('hashchange', onHash)
    return () => { controller.abort(); window.removeEventListener('hashchange', onHash) }
  }, [])
  useEffect(() => { document.documentElement.lang = language }, [language])

  const selected = evidence?.models.find((entry) => entry.manifest.model_version === selectedVersion)
  const active = evidence?.models.find((entry) => entry.manifest.model_version === evidence.route.champion)
  const report = selected?.evaluation
  const benchmark = evidence?.benchmark.scenarios[0]
  const drift = evidence?.monitoring[driftKey]

  async function requestForecast(event: React.FormEvent) {
    event.preventDefault()
    if (!observation || busy) return
    setInferenceError(false)
    setPrediction(undefined)
    setBusy(true)
    try {
      const response = await fetch('/api/v1/forecast', {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(observation), signal: AbortSignal.timeout(6000),
      })
      if (!response.ok) throw new Error('Prediction unavailable')
      setPrediction(await response.json() as Prediction)
    } catch { setInferenceError(true) }
    finally { setBusy(false) }
  }

  return <div className="shell">
    <aside className="sidebar">
      <a className="brand" href="#overview" aria-label="Enterprise MLOps">
        <span className="mark" aria-hidden="true">▰</span>
        <span>Enterprise<span> MLOps</span><small>CONTROL PLATFORM</small></span>
      </a>
      <p className="nav-label">{copy.label}</p>
      <nav aria-label={copy.label}>
        {tabs.map((entry, index) => <a key={entry} className={entry === tab ? 'active' : ''} aria-current={entry === tab ? 'page' : undefined} href={'#' + entry}><span aria-hidden="true">{symbols[index]}</span>{copy.nav[index]}</a>)}
      </nav>
      <div className="sidebar-footer">
        <span>{copy.data}</span><a href="https://fred.stlouisfed.org/series/WPU1017">BLS / FRED · WPU1017</a>
        <span>{copy.private}</span>
      </div>
    </aside>
    <main>
      <header className="topline">
        <div><span className="workspace">{copy.readOnly}</span><Badge tone={online ? 'green' : 'neutral'}>{online ? copy.live : (language === 'en' ? 'Service unavailable' : 'Service indisponible')}</Badge></div>
        <div className="top-actions">
          <a className="repo-link" href={repository}>{copy.repository}</a>
          <div className="language" aria-label="Language"><button type="button" aria-pressed={language === 'en'} onClick={() => setLanguage('en')}>EN</button><button type="button" aria-pressed={language === 'fr'} onClick={() => setLanguage('fr')}>FR</button></div>
        </div>
      </header>
      <div className="content">
        <section className="page-head">
          <div><h1>{tab === 'overview' ? (language === 'en' ? 'MLOps overview' : 'Vue d’ensemble MLOps') : copy.nav[tabs.indexOf(tab)]}</h1><p>{copy.subtitle}</p></div>
          {evidence && <a className="action" href="/evidence/release.json" download="mlops-release.json">{copy.evidence} <span aria-hidden="true">↓</span></a>}
        </section>
        {!evidence && <p role={error ? 'alert' : 'status'}>{error ? copy.error : copy.loading}</p>}
        {evidence && selected && report && <>
          {tab === 'overview' && <>
            <section className="tiles" aria-label={copy.service}>
              <Metric label={copy.model} value={'v' + evidence.route.champion} detail={copy.market} />
              <Metric label={copy.wape} value={percent(active?.evaluation.metrics.test_wape, language)} detail={copy.baseline + ' ' + percent(active?.evaluation.metrics.baseline_wape, language)} />
              <Metric label={copy.samples} value={active?.evaluation.test_rows} detail={copy.actualData} />
              <Metric label={copy.latency} value={format(benchmark?.p95_ms, language) + ' ms'} detail={'HTTP · ' + (benchmark?.requests ?? 0) + ' requests'} />
            </section>
            <div className="dashboard">
              <section className="card chart-card">
                <div className="card-head"><div><h2>{copy.compare}</h2><p>{selected.evaluation.test_first.slice(0, 7)} – {selected.evaluation.test_last.slice(0, 7)} · {copy.points}</p></div><select aria-label={copy.model} value={selectedVersion} onChange={(event) => setSelectedVersion(Number(event.target.value))}>{evidence.models.map((item) => <option key={item.manifest.model_version} value={item.manifest.model_version}>{'v' + item.manifest.model_version}</option>)}</select></div>
                <div className="plot" role="img" aria-label={copy.compare + ' ' + copy.actual + ' / ' + copy.predicted}>
                  <ResponsiveContainer width="100%" height="100%">
                    <LineChart data={report.points} margin={{top: 10, right: 12, bottom: 1, left: -12}}>
                      <CartesianGrid vertical={false} stroke="#28413c" strokeDasharray="3 5" />
                      <XAxis dataKey="month" tickFormatter={(value: string) => value.slice(0, 7)} minTickGap={37} axisLine={false} tickLine={false} stroke="#a4b9ae" fontSize={12} />
                      <YAxis domain={['auto', 'auto']} axisLine={false} tickLine={false} stroke="#a4b9ae" fontSize={12} />
                      <Tooltip labelFormatter={(value) => String(value)} formatter={(value) => format(Number(value), language)} contentStyle={{background: '#172522', border: '1px solid #3b574e', borderRadius: 9, color: '#edf7ef'}} itemStyle={{color: '#edf7ef'}} />
                      <Line type="linear" dataKey="actual" stroke="#92ebbd" strokeWidth={2.5} dot={false} name={copy.actual} isAnimationActive={false} />
                      <Line type="linear" dataKey="forecast" stroke="#f4ba7f" strokeWidth={2.2} strokeDasharray="5 4" dot={false} name={copy.predicted} isAnimationActive={false} />
                    </LineChart>
                  </ResponsiveContainer>
                </div>
                <div className="legend"><span><i />{copy.actual}</span><span><i />{copy.predicted}</span></div>
              </section>
              <section className="card pipeline">
                <div className="card-head"><div><h2>{copy.pipeline}</h2><p>{copy.captured}</p></div></div>
                {[[copy.initial, 'Apache Airflow · MLflow'], [copy.monitoring, 'Prometheus · Evidently'], [copy.retrain, 'Apache Airflow · MLflow'], [copy.rollback, 'FastAPI · Registry']].map(([label, secondary]) => <div className="stage" key={label}><span className="check" aria-hidden="true">✓</span><div><strong>{label}</strong><small>{secondary}</small></div></div>)}
                <a className="text-link" href="#runs">{copy.runs} <span aria-hidden="true">›</span></a>
              </section>
            </div>
            <section className="card scope"><h2>{copy.service}</h2><ul><li>{copy.public}</li><li>{copy.local}</li><li>{copy.backlog}</li></ul></section>
          </>}
          {tab === 'runs' && <section className="card">
            <div className="card-head"><div><h2>{copy.runs}</h2><p>{copy.date} · {date(evidence.generated_at, language)}</p></div></div>
            <div className="table-scroll"><table><thead><tr><th>DagRun / check</th><th>{copy.status}</th><th>Duration</th><th>SHA-256</th></tr></thead><tbody>
              {evidence.airflow_checks.map((run) => <tr key={run.log}><td>{run.log}</td><td><Badge>{run.state === 'success' ? copy.succeeded : run.state}</Badge></td><td>{format(run.duration_seconds, language)} s</td><td><code>{compact(run.sha256)}</code></td></tr>)}
            </tbody></table></div>
            <div className="cards two">
              {evidence.models.map((item) => <div className="subcard" key={item.manifest.model_version}><h3>{item.manifest.model_version === evidence.route.champion ? copy.initial : copy.retrain}</h3>
                <dl><dt>Airflow run ID</dt><dd><code>{item.airflow_run_id}</code></dd><dt>MLflow run ID</dt><dd><code>{item.manifest.mlflow_run_id}</code></dd><dt>{copy.quality}</dt><dd>{item.quality.status} · {format(item.quality.checks.rows, language, 0)}</dd></dl>
              </div>)}
            </div>
          </section>}
          {tab === 'registry' && <>
            <div className="cards two">{evidence.models.map((item) => <section className="card" key={item.manifest.model_version}>
              <div className="card-head"><div><h2>{copy.market} · v{item.manifest.model_version}</h2><p>{copy.evaluation} · {item.evaluation.test_first} – {item.evaluation.test_last}</p></div><Badge tone={item.manifest.model_version === evidence.route.champion ? 'green' : 'amber'}>{item.manifest.model_version === evidence.route.champion ? copy.champion : copy.challenger}</Badge></div>
              <dl><dt>{copy.wape}</dt><dd>{percent(item.evaluation.metrics.test_wape, language)}</dd><dt>{copy.baseline}</dt><dd>{percent(item.evaluation.metrics.baseline_wape, language)}</dd><dt>Dataset SHA-256</dt><dd><code>{item.manifest.dataset_version}</code></dd><dt>{copy.signed}</dt><dd><code>{item.manifest.artifact_sha256}</code></dd><dt>Git</dt><dd><a href={repository + '/commit/' + item.manifest.git_commit}>{compact(item.manifest.git_commit)}</a></dd><dt>{copy.status}</dt><dd>{item.evaluation.status === 'validated' ? copy.validated : item.evaluation.status}</dd></dl>
            </section>)}</div>
            <section className="card"><div className="card-head"><div><h2>{copy.stage}</h2><p>{copy.rollback} · {format(evidence.deployment.rollback_ms, language)} ms</p></div></div><div className="table-scroll"><table><thead><tr><th>Action</th><th>{copy.model}</th><th>{copy.date}</th></tr></thead><tbody>{evidence.deployment.decisions.map((item) => <tr key={item.occurred_at + item.action}><td>{item.action}</td><td>v{item.version}</td><td>{item.occurred_at.replace('T', ' ').slice(0, 19)} UTC</td></tr>)}</tbody></table></div></section>
          </>}
          {tab === 'monitoring' && drift && <>
            <section className="card"><div className="card-head"><div><h2>{copy.monitoring}</h2><p>{driftKey === 'historical' ? copy.observed : copy.injected}</p></div><select aria-label={copy.monitoring} value={driftKey} onChange={(event) => setDriftKey(event.target.value as typeof driftKey)}><option value="injected_replay">{copy.injected}</option><option value="historical">{copy.observed}</option></select></div>
              {driftKey === 'injected_replay' && <div className="tiles mini"><Metric label={copy.detection} value={percent(drift.controlled_replay.detection_rate, language)} detail={drift.controlled_replay.windows + ' windows'} /><Metric label={copy.falseAlarm} value={percent(drift.controlled_replay.false_positive_rate, language)} detail={'n = ' + drift.controlled_replay.samples_to_detection} /></div>}
              <div className="table-scroll"><table><thead><tr><th>{copy.feature}</th><th>PSI</th><th>KS</th><th>{copy.status}</th></tr></thead><tbody>{Object.entries(drift.features).map(([name, item]) => <tr key={name}><td><code>{name}</code></td><td>{format(item.psi, language, 3)}</td><td>{format(item.ks_statistic, language, 3)}</td><td><Badge tone={item.flagged ? 'amber' : 'neutral'}>{item.flagged ? copy.flagged : copy.stable}</Badge></td></tr>)}</tbody></table></div>
            </section>
            <section className="card"><div className="card-head"><div><h2>{copy.load}</h2><p>FastAPI · Prometheus</p></div><a className="text-link" href="/evidence/prometheus.txt">{language === 'fr' ? 'Métriques brutes' : 'Raw metrics'}</a></div>
              <div className="table-scroll"><table><thead><tr><th>{copy.clients}</th><th>p50 ms</th><th>p95 ms</th><th>p99 ms</th><th>HTTP req/s</th></tr></thead><tbody>{evidence.benchmark.scenarios.map((row) => <tr key={row.concurrency}><td>{row.concurrency}</td><td>{format(row.p50_ms, language)}</td><td>{format(row.p95_ms, language)}</td><td>{format(row.p99_ms, language)}</td><td>{format(row.requests_per_second, language)}</td></tr>)}</tbody></table></div>
            </section>
          </>}
          {tab === 'playground' && active && observation && <div className="cards two">
            <section className="card"><div className="card-head"><div><h2>{copy.input}</h2><p>POST /api/v1/forecast · v{evidence.route.champion}</p></div></div>
              <form onSubmit={requestForecast}>
                <label>{language === 'fr' ? 'Mois' : 'Month'}<input type="month" value={observation.month.slice(0, 7)} required onChange={(event) => setObservation({...observation, month: event.target.value + '-01'})} /></label>
                {(['latest', 'lag_1', 'lag_2', 'lag_3', 'lag_12'] as const).map((field) => <label key={field}>{field}<input type="number" step="any" min="0.1" max="5000" required value={Number.isNaN(observation[field]) ? '' : observation[field]} onChange={(event) => setObservation({...observation, [field]: event.target.valueAsNumber})} /></label>)}
                <div className="form-actions"><button className="primary" type="submit" disabled={busy}>{busy ? copy.working : copy.request}</button><button type="button" onClick={() => setObservation(active.evaluation.forecast_example)}>{copy.useExample}</button></div>
              </form>
            </section>
            <section className="card" aria-live="polite"><div className="card-head"><div><h2>{copy.output}</h2><p>Cloudflare Pages · {copy.market}</p></div></div>
              {inferenceError && <p role="alert">{copy.error}</p>}{prediction && <><div className="response"><strong>{format(prediction.forecast, language, 3)}</strong><small>{copy.points} · {prediction.month}</small></div><pre>{JSON.stringify(prediction, null, 2)}</pre></>}
            </section>
          </div>}
          {tab === 'architecture' && <section className="card"><h2>{copy.service}</h2><p><a className="text-link" href="https://steelpricing-intelligence-studio.pages.dev">SteelPricing Intelligence Studio ↗</a></p><p><a className="text-link" href="https://github.com/Simo-Mesbahi/enterprise-mlops-control-platform/blob/main/evidence/steelpricing-integration.json">{language === "fr" ? "Preuves de l’intégration Airflow et MLflow" : "Airflow and MLflow integration evidence"}</a></p><ul className="scope-list"><li>{copy.public}</li><li>{copy.local}</li><li>{copy.backlog}</li></ul>
            <div className="table-scroll"><table><thead><tr><th>Service</th><th>Version</th></tr></thead><tbody>{Object.entries(evidence.services).map(([name, version]) => <tr key={name}><td>{name}</td><td>{version}</td></tr>)}</tbody></table></div>
            <p><a className="text-link" href={repository + '/blob/main/docs/ARCHITECTURE.md'}>{copy.nav[5]} <span aria-hidden="true">↗</span></a></p>
          </section>}
        </>}
        {evidence && <footer><span>BLS / FRED WPU1017</span><span>{copy.date} · {date(evidence.generated_at, language)}</span><code>{compact(evidence.git_commit)}</code></footer>}
      </div>
    </main>
  </div>
}

createRoot(document.getElementById('root')!).render(<App />)
