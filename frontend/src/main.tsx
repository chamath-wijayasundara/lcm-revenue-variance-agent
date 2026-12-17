import {useEffect, useState, type FormEvent, type ReactNode} from 'react';
import {createRoot} from 'react-dom/client';
import {api, post, decimal, waitForJob, type CaseRef, type Detail, type Draft, type Evidence, type Issue, type Upload, type Variance, type VariancePage} from './api';
import './style.css';

const monthText = (period: string) => period.slice(0, 4) + '-' + period.slice(4);
const label = (value: string) => value.replaceAll('_', ' ');
const message = (error: unknown) => error instanceof Error ? error.message : 'Request failed';

function Panel({title, children}: {title: string; children: ReactNode}) {
  return <section className="panel"><h2>{title}</h2>{children}</section>;
}

function Imports({onActivated}: {onActivated: () => void}) {
  const [uploads, setUploads] = useState<Upload[]>([]);
  const [selected, setSelected] = useState<Upload | null>(null);
  const [issues, setIssues] = useState<Issue[]>([]);
  const [ack, setAck] = useState(false);
  const [confirm, setConfirm] = useState(false);
  const [status, setStatus] = useState('');
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);

  const refresh = () => api<Upload[]>('/uploads').then(setUploads);
  useEffect(() => {refresh().catch(error => setError(message(error)));}, []);

  async function open(id: string) {
    const [upload, response] = await Promise.all([
      api<Upload>('/uploads/' + id), api<{items: Issue[]; total: number}>('/uploads/' + id + '/issues'),
    ]);
    setSelected(upload);
    setIssues(response.items);
    setAck(false);
    setConfirm(false);
  }

  async function run(action: () => Promise<void>) {
    setError('');
    setBusy(true);
    try { await action(); } catch (error) {setError(message(error));}
    finally {setBusy(false); setStatus(''); await refresh().catch(error => setError(message(error)));}
  }

  function upload(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const body = new FormData(event.currentTarget);
    void run(async () => {
      const result = await api<CaseRef>('/uploads', {method: 'POST', body});
      try {await waitForJob(result.job_id, setStatus);}
      finally {await open(result.id);}
    });
  }

  function activate() {
    if (!selected) return;
    void run(async () => {
      const response = await post<{job_id?: string}>('/uploads/' + selected.id + '/activate', {
        expected_snapshot: selected.active_snapshot,
        acknowledgments: ack ? [...new Set(issues.filter(issue => issue.requires_ack).map(issue => issue.code))] : [],
      });
      if (response.job_id) await waitForJob(response.job_id, setStatus);
      await open(selected.id);
      onActivated();
    });
  }

  const warning = issues.some(issue => issue.requires_ack);
  return <div className="split">
    <div>
      <Panel title="Upload a workbook">
        <form onSubmit={upload} className="form-grid">
          <label>Dataset<select name="kind"><option value="plan">Annual operating plan</option><option value="actual">Monthly actuals</option></select></label>
          <label>Reporting currency<input name="currency" defaultValue="USD" required pattern="[A-Z]{3}" maxLength={3}/></label>
          <label className="wide">Excel workbook<input type="file" name="file" accept=".xlsx" required/></label>
          <button className="primary" disabled={busy}>Validate upload</button>
        </form>
        {status && <p role="status">{label(status)}</p>}
        {error && <p className="error" role="alert">{error}</p>}
      </Panel>
      <Panel title="Uploads">
        {uploads.length === 0 && <p className="muted">No workbooks uploaded.</p>}
        <div className="list">{uploads.map(item => <button key={item.id} disabled={busy} onClick={() => void run(() => open(item.id))}>
          <span>{item.filename}</span><span className="tag">{label(item.status)}</span>
        </button>)}</div>
      </Panel>
    </div>
    <Panel title="Import preview">
      {!selected ? <p className="muted">Select an upload to see its validation results.</p> : <>
        <h3>{selected.filename}</h3>
        <dl className="metrics"><div><dt>Rows</dt><dd>{selected.row_count}</dd></div>
          <div><dt>Total ({selected.currency})</dt><dd>{decimal(selected.total)}</dd></div>
          <div><dt>Issues</dt><dd>{selected.issue_count}</dd></div></dl>
        {issues.length > 0 && <ul className="issues">{issues.map((issue, index) =>
          <li key={index}><strong>{label(issue.code)}</strong> {issue.detail} <small>{issue.locator}</small></li>)}</ul>}
        {selected.status === 'ready' && <div className="actions">
          {warning && <label className="check"><input type="checkbox" checked={ack} onChange={event => setAck(event.target.checked)}/>Acknowledge fiscal-period warnings</label>}
          <label className="check"><input type="checkbox" checked={confirm} onChange={event => setConfirm(event.target.checked)}/>Confirm activation of this workbook revision</label>
          <button className="primary" disabled={busy || !confirm || (warning && !ack)} onClick={activate}>Activate workbook</button>
        </div>}
      </>}
    </Panel>
  </div>;
}

function Investigation({detail, refresh}: {detail: Detail; refresh: () => Promise<void>}) {
  const [current, setCurrent] = useState<CaseRef | null>(null);
  const [draft, setDraft] = useState<Draft | null>(null);
  const [source, setSource] = useState<(Evidence & {id: string}) | null>(null);
  const [error, setError] = useState('');
  const [status, setStatus] = useState('');
  const [busy, setBusy] = useState(false);
  const [reason, setReason] = useState('');
  const [cutoff, setCutoff] = useState('');
  const [mode, setMode] = useState('retrospective');

  async function run(action: () => Promise<void>) {
    setBusy(true);
    setError('');
    try {await action();}
    catch (error) {setError(message(error));}
    finally {setBusy(false); setStatus('');}
  }

  async function load(item: CaseRef) {
    setCurrent(item);
    setDraft(null);
    setSource(null);
    await waitForJob(item.job_id, setStatus);
    const response = await api<{result: Draft}>('/investigations/' + item.id);
    setDraft(response.result);
  }

  function investigate(retry: boolean) {
    void run(async () => {
      const item = await post<CaseRef>('/variances/' + detail.id + '/investigations',
        {cutoff: cutoff || null, mode, retry});
      await refresh();
      await load(item);
    });
  }

  function review(decision: string) {
    if (!current) return;
    void run(async () => {
      await post('/explanations/' + current.id + '/reviews',
        {decision, reason, idempotency_key: crypto.randomUUID()});
      setReason('');
      await refresh();
    });
  }

  return <Panel title="Investigation">
    <p className="muted">No market news supplied</p>
    {detail.active && detail.material && <div className="form-grid">
      <label>Evidence cutoff<input type="date" value={cutoff} onChange={event => setCutoff(event.target.value)}/></label>
      <label>Evidence mode<select value={mode} onChange={event => setMode(event.target.value)}><option value="retrospective">Retrospective</option><option value="as_of">As of cutoff</option></select></label>
      <button className="primary" disabled={busy} onClick={() => investigate(false)}>Investigate</button>
      {error && current && <button disabled={busy} onClick={() => investigate(true)}>Retry investigation</button>}
    </div>}
    {status && <p role="status">{label(status)}</p>}
    {error && <p className="error" role="alert">{error}</p>}
    {detail.investigations.length > 0 && <details><summary>Investigation history</summary>
      <div className="list">{detail.investigations.map(item =>
        <button key={item.id} disabled={busy} onClick={() => void run(() => load(item))}>{item.cutoff} · {item.id.slice(0, 8)}</button>)}</div>
    </details>}
    {draft && <>
      <div className="draft"><span className="tag">{draft.outcome} · {draft.confidence} confidence</span>
        <p>{draft.summary}</p><small>{label(draft.mode)} · cutoff {draft.cutoff}</small>
        {draft.drivers.map((driver, index) => <div key={index} className="driver"><strong>{driver.category}</strong><p>{driver.claim}</p>
          {driver.evidence_ids.map((id, citation) => <button className="citation" key={id} onClick={() => void run(async () => {
            setSource({...await api<Evidence>('/evidence/' + id), id});
          })}>Open source {citation + 1}</button>)}</div>)}
        {draft.limitations.length > 0 && <><h3>Limitations</h3><ul>{draft.limitations.map((text, index) => <li key={index}>{text}</li>)}</ul></>}
        {draft.conflicts.length > 0 && <><h3>Conflicts</h3><ul>{draft.conflicts.map((text, index) => <li key={index}>{text}</li>)}</ul></>}
      </div>
      {source && <div className="source"><h3>{source.title}</h3>
        <small>{source.locator} {source.date}</small>{source.status && <p>{source.status}</p>}
        <p className="excerpt">{source.text}</p>
        {source.kind === 'pdf' && <a href={`/api/v1/evidence/${source.id}/pdf#page=${source.locator.split(' ').at(-1)}`} target="_blank" rel="noreferrer">Open PDF page</a>}</div>}
      {detail.active && !detail.review_history.some(item => item.draft_id === current?.id) &&
        !['approved', 'unresolved'].includes(detail.review_state) && <div className="actions">
          <label>Review reason<textarea value={reason} onChange={event => setReason(event.target.value)}/></label>
          <div className="button-row"><button className="primary" disabled={busy} onClick={() => review(draft.outcome === 'insufficient' ? 'close_unresolved' : 'approve')}>
            {draft.outcome === 'insufficient' ? 'Close as unresolved' : 'Approve explanation'}</button>
            <button disabled={busy || !reason.trim()} onClick={() => review('reject')}>Reject</button></div>
        </div>}
    </>}
    {detail.review_history.length > 0 && <details open><summary>Review history</summary>
      <ul>{detail.review_history.map(event => <li key={event.id}>{event.state} · {event.timestamp.slice(0, 10)} {event.reason}</li>)}</ul>
    </details>}
  </Panel>;
}

function Workbench({revision}: {revision: number}) {
  const [month, setMonth] = useState('');
  const [customer, setCustomer] = useState('');
  const [direction, setDirection] = useState('');
  const [material, setMaterial] = useState(false);
  const [review, setReview] = useState('');
  const [rows, setRows] = useState<Variance[]>([]);
  const [totals, setTotals] = useState<VariancePage["totals"]>(null);
  const [detail, setDetail] = useState<Detail | null>(null);
  const [cursor, setCursor] = useState<string | null>(null);
  const [snapshot, setSnapshot] = useState<string | null>(null);
  const [selectedSnapshot, setSelectedSnapshot] = useState('');
  const [snapshots, setSnapshots] = useState<{id: string; active: boolean}[]>([]);
  useEffect(() => {
    api<{items: {id: string; active: boolean}[]}>('/snapshots').then(result => setSnapshots(result.items))
      .catch(error => setError(message(error)));
  }, [revision]);
  const [error, setError] = useState('');
  const [loading, setLoading] = useState(true);

  function query(next?: string) {
    const params = new URLSearchParams();
    if (month) params.set('month', month);
    if (customer) params.set('customer', customer);
    if (direction) params.set('direction', direction);
    if (material) params.set('material', 'true');
    if (review) params.set('review_state', review);
    if (selectedSnapshot) params.set('snapshot', selectedSnapshot);
    if (next && snapshot) {params.set('snapshot', snapshot); params.set('cursor', next);}
    return api<VariancePage>('/variances?' + params);
  }

  useEffect(() => {
    let ignore = false;
    setLoading(true);
    setError('');
    query().then(response => {
      if (!ignore) {setRows(response.items); setCursor(response.next_cursor); setSnapshot(response.snapshot_id); setTotals(response.totals);}
    }).catch(error => {if (!ignore) setError(message(error));}).finally(() => {if (!ignore) setLoading(false);});
    return () => {ignore = true;};
  }, [month, customer, direction, material, review, revision, selectedSnapshot]);

  async function open(id: string) {
    const response = await api<Detail>('/variances/' + id);
    setDetail(response);
    setRows(current => current.map(row => row.id === id ? {...row, review_state: response.review_state} : row));
  }

  if (detail) return <>
    <button className="back" onClick={() => setDetail(null)}>← Back to variances</button>
    <h1>{detail.name}</h1>
    <p className="muted">{monthText(detail.period)} · {detail.currency} · {label(detail.review_state)}</p>
    <div className="split">
      <Panel title="Financial detail">
        <dl className="metrics">{([['Plan', detail.plan], ['Actual', detail.actual], ['Variance', detail.variance]] as const)
          .map(([name, value]) => <div key={name}><dt>{name}</dt><dd>{decimal(value)}</dd></div>)}</dl>
        <p>{detail.percentage === null ? label(detail.baseline_flag || detail.coverage) : decimal(detail.percentage) + '%'}</p>
        <h3>Source rows</h3>
        {detail.plan_source && <p>Plan · <a href={`/api/v1/uploads/${detail.plan_source.upload_id}/workbook`}>{detail.plan_source.locator}</a></p>}
        <ul>{detail.actual_sources.map(row => <li key={row.locator}><a href={`/api/v1/uploads/${row.upload_id}/workbook`}>{row.locator}</a> · {row.revenue_date} · {decimal(row.amount)}</li>)}</ul>
        <h3>Actual by product</h3>
        <ul>{Object.entries(detail.products).map(([name, amount]) => <li key={name}>{name} · {decimal(amount)}</li>)}</ul>
      </Panel>
      <Investigation key={detail.id} detail={detail} refresh={() => open(detail.id)}/>
    </div>
  </>;

  return <Panel title="Customer variances">
    <div className="filters">
      <label>Snapshot<select value={selectedSnapshot} onChange={event => setSelectedSnapshot(event.target.value)}>
        <option value="">Current</option>{snapshots.filter(item => !item.active).map(item =>
          <option key={item.id} value={item.id}>History · {item.id.slice(0, 8)}</option>)}</select></label>
      <label>Fiscal month<input type="month" value={month} onChange={event => setMonth(event.target.value)}/></label>
      <label>Customer<input placeholder="Name or Golden ID" value={customer} onChange={event => setCustomer(event.target.value)}/></label>
      <label>Direction<select value={direction} onChange={event => setDirection(event.target.value)}><option value="">All directions</option><option value="under">Under plan</option><option value="over">Over plan</option><option value="on_plan">On plan</option></select></label>
      <label>Review<select value={review} onChange={event => setReview(event.target.value)}><option value="">All states</option><option value="pending">Pending</option><option value="approved">Approved</option><option value="unresolved">Unresolved</option><option value="rejected">Rejected</option></select></label>
      <label className="check"><input type="checkbox" checked={material} onChange={event => setMaterial(event.target.checked)}/>Material only</label>
    </div>
    {error && <p className="error" role="alert">{error}</p>}
    {!loading && totals && <dl className="metrics" aria-label="Totals for comparable variances">
      <div><dt>Comparable rows</dt><dd>{totals.comparable}</dd></div>
      <div><dt>Plan ({totals.currency})</dt><dd>{decimal(totals.plan)}</dd></div>
      <div><dt>Actual ({totals.currency})</dt><dd>{decimal(totals.actual)}</dd></div>
      <div><dt>Variance ({totals.currency})</dt><dd>{decimal(totals.variance)}</dd></div>
      <div><dt>Variance %</dt><dd>{totals.percentage === null ? '—' : decimal(totals.percentage) + '%'}</dd></div>
    </dl>}
    {loading ? <p role="status">Loading variances…</p> : rows.length === 0 ? <p className="muted">No matching variances.</p> :
      <div className="table-wrap"><table><thead><tr>{['Customer', 'Month', 'Currency', 'Plan', 'Actual', 'Variance', 'Variance %', 'Review'].map(item => <th key={item}>{item}</th>)}</tr></thead>
        <tbody>{rows.map(row => <tr key={row.id}>
          <td><button className="link" onClick={() => open(row.id).catch(error => setError(message(error)))}>{row.name}</button></td>
          <td>{monthText(row.period)}</td><td>{row.currency}</td><td className="number">{decimal(row.plan)}</td>
          <td className="number">{decimal(row.actual)}</td><td className={'number ' + (row.direction || '')}>{decimal(row.variance)}</td>
          <td>{row.percentage !== null ? decimal(row.percentage) + '%' : label(row.baseline_flag || row.coverage)}</td>
          <td><span className="tag">{label(row.review_state)}</span></td></tr>)}</tbody></table></div>}
    {cursor && <button onClick={() => query(cursor).then(response => {
      setRows(items => [...items, ...response.items]); setCursor(response.next_cursor);
    }).catch(error => setError(message(error)))}>Load more</button>}
  </Panel>;
}

function App() {
  const [tab, setTab] = useState<'variances' | 'imports'>('variances');
  const [revision, setRevision] = useState(0);
  return <><header><div><strong>Revenue variance</strong><nav aria-label="Workbench">
    <button aria-current={tab === 'variances' ? 'page' : undefined} onClick={() => setTab('variances')}>Variances</button>
    <button aria-current={tab === 'imports' ? 'page' : undefined} onClick={() => setTab('imports')}>Imports</button>
  </nav></div></header><main>
    {tab === 'variances' ? <Workbench revision={revision}/> : <Imports onActivated={() => setRevision(value => value + 1)}/>}
  </main></>;
}

createRoot(document.getElementById('root')!).render(<App/>);
