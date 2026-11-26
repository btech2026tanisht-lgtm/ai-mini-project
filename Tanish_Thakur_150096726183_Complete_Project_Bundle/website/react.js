const { useState, useMemo, useEffect } = React;

const API_BASE_URL = window.location.protocol.startsWith('http')
  ? window.location.origin
  : 'http://127.0.0.1:8000';

const TAXONOMY_CATEGORIES = [
  'Battery & Hardware',
  'Delivery Delay',
  'App & Bluetooth Sync',
  'Customer Support',
  'Refund & Warranty',
  'Packaging Damage',
];

function App() {
  const [reviewsText, setReviewsText] = useState('');
  const [mode, setMode] = useState('builtin');
  const [apiKey, setApiKey] = useState('');
  const [reportData, setReportData] = useState(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState('');
  const [statusMsg, setStatusMsg] = useState('');
  const [backendOnline, setBackendOnline] = useState(false);
  const [activeFilter, setActiveFilter] = useState('ALL');
  const [searchQuery, setSearchQuery] = useState('');

  useEffect(() => {
    let cancelled = false;
    async function init() {
      try {
        const healthRes = await fetch(`${API_BASE_URL}/health`);
        if (!healthRes.ok) throw new Error('Health check failed');
        if (!cancelled) setBackendOnline(true);

        const sampleRes = await fetch(`${API_BASE_URL}/sample-reviews`);
        if (sampleRes.ok) {
          const sample = await sampleRes.json();
          if (!cancelled && sample.reviews_text) {
            setReviewsText(sample.reviews_text);
            const reportRes = await fetch(`${API_BASE_URL}/analyze-report`, {
              method: 'POST',
              headers: { 'Content-Type': 'application/json' },
              body: JSON.stringify({ reviews_text: sample.reviews_text, mode: 'builtin' }),
            });
            if (reportRes.ok) {
              const rep = await reportRes.json();
              if (!cancelled) {
                setReportData(rep);
                setStatusMsg(`Loaded & analyzed ${rep.summary.total} sample reviews via FastAPI.`);
              }
            }
          }
        }
      } catch (err) {
        if (!cancelled) {
          setBackendOnline(false);
          setError('FastAPI backend not detected. Run "python3 app.py" in the project root to connect.');
        }
      }
    }
    init();
    return () => { cancelled = true; };
  }, []);

  const handleLoadSample = async () => {
    setError('');
    setStatusMsg('');
    try {
      const response = await fetch(`${API_BASE_URL}/sample-reviews`);
      if (!response.ok) throw new Error('Failed to fetch sample reviews from backend.');
      const data = await response.json();
      setReviewsText(data.reviews_text || '');
      setBackendOnline(true);
      setStatusMsg('Loaded 25 AeroPulse customer reviews.');
    } catch (err) {
      setError(`Backend connection error: ${err.message}. Ensure app.py is running on port 8000.`);
    }
  };

  const handleFileUpload = (event) => {
    const file = event.target.files?.[0];
    if (!file) return;
    const reader = new FileReader();
    reader.onload = (e) => {
      setReviewsText(e.target.result || '');
      setError('');
      setStatusMsg(`Loaded "${file.name}". Click 'Analyze Feedback & Generate Report'.`);
    };
    reader.readAsText(file);
  };

  const handleAnalyze = async () => {
    if (!reviewsText.trim()) {
      setError('Please paste reviews, upload a CSV, or click "Load 25 Sample Reviews" first.');
      return;
    }
    if (mode === 'gemini' && !apiKey.trim()) {
      setError('Please enter your Google Gemini API Key or switch to Built-in Few-Shot Engine.');
      return;
    }

    setLoading(true);
    setError('');
    setStatusMsg('Analyzing customer feedback...');

    try {
      const response = await fetch(`${API_BASE_URL}/analyze-report`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          reviews_text: reviewsText,
          mode,
          api_key: mode === 'gemini' ? apiKey.trim() : null,
        }),
      });

      if (!response.ok) {
        const errData = await response.json().catch(() => ({}));
        throw new Error(errData.detail || `Server responded with ${response.status}`);
      }

      const data = await response.json();
      setReportData(data);
      setBackendOnline(true);
      setActiveFilter('ALL');
      setStatusMsg(`Analysis complete: ${data.summary.total} reviews processed.`);
    } catch (err) {
      setError(`Analysis failed: ${err.message}`);
      setStatusMsg('');
    } finally {
      setLoading(false);
    }
  };

  const handleCopyMarkdown = async () => {
    if (!reportData?.markdown_report) return;
    try {
      await navigator.clipboard.writeText(reportData.markdown_report);
      setStatusMsg('Markdown report copied to clipboard!');
    } catch (_) {
      setError('Clipboard copy failed; please use Download Report (.md).');
    }
  };

  const handleDownloadMarkdown = () => {
    if (!reportData?.markdown_report) return;
    const blob = new Blob([reportData.markdown_report], { type: 'text/markdown;charset=utf-8;' });
    const url = URL.createObjectURL(blob);
    const link = document.createElement('a');
    link.href = url;
    link.download = 'AeroPulse_Customer_Feedback_Report.md';
    document.body.appendChild(link);
    link.click();
    document.body.removeChild(link);
    URL.revokeObjectURL(url);
    setStatusMsg('Downloaded AeroPulse_Customer_Feedback_Report.md.');
  };

  const handleDownloadCsv = () => {
    if (!reportData?.reviews?.length) return;
    const header = ['Review_ID', 'Channel', 'Product', 'Rating', 'Sentiment', 'Primary_Issue', 'Secondary_Issue', 'Is_Sarcasm', 'SLA_Breach', 'Feedback_Text'];
    const esc = (v) => `"${String(v ?? '').replace(/"/g, '""')}"`;
    const rows = [
      header.join(','),
      ...reportData.reviews.map((r) =>
        [r.id, r.channel, r.product, r.rating, r.sentiment, r.primary_issue, r.secondary_issue, r.is_sarcasm, r.sla_breach || 'None', r.text].map(esc).join(',')
      ),
    ];
    const blob = new Blob([rows.join('\n')], { type: 'text/csv;charset=utf-8;' });
    const url = URL.createObjectURL(blob);
    const link = document.createElement('a');
    link.href = url;
    link.download = 'AeroPulse_Classified_Feedback.csv';
    document.body.appendChild(link);
    link.click();
    document.body.removeChild(link);
    URL.revokeObjectURL(url);
    setStatusMsg('Exported AeroPulse_Classified_Feedback.csv.');
  };

  const results = reportData?.reviews || [];
  const summary = reportData?.summary;

  const filteredResults = useMemo(() => {
    const q = searchQuery.trim().toLowerCase();
    return results.filter((r) => {
      if (activeFilter === 'SARCASM' && !r.is_sarcasm) return false;
      if (activeFilter === 'SLA' && !r.sla_breach) return false;
      if (['NEGATIVE', 'NEUTRAL', 'POSITIVE'].includes(activeFilter) && r.sentiment.toUpperCase() !== activeFilter) {
        return false;
      }
      if (q) {
        const hay = `${r.id} ${r.channel} ${r.product} ${r.primary_issue} ${r.secondary_issue} ${r.text}`.toLowerCase();
        if (!hay.includes(q)) return false;
      }
      return true;
    });
  }, [results, activeFilter, searchQuery]);

  const maxClusterCount = useMemo(() => {
    if (!reportData?.complaint_clusters?.length) return 1;
    return Math.max(1, ...reportData.complaint_clusters.map((c) => c.count));
  }, [reportData]);

  return (
    <div style={styles.page}>
      <header style={styles.header}>
        <div style={styles.headerInner}>
          <div>
            <span style={styles.badge}>AeroPulse Electronics • React 18 + FastAPI Intelligence</span>
            <h1 style={styles.title}>Customer Feedback Analysis &amp; Insights Engine</h1>
            <p style={styles.subtitle}>
              Multi-channel sentiment classification, sarcasm detection, SLA breach auditing &amp; 30-60-90 day roadmap
            </p>
          </div>
          <div style={styles.headerRight}>
            <div style={styles.navLinks}>
              <a href="index.html" style={styles.navLink}>&larr; Full Project Report</a>
              <a href="analyzer.html" style={styles.navLink}>HTML Analyzer</a>
            </div>
            <div style={styles.statusPill}>
              <span style={{ ...styles.dot, background: backendOnline ? '#22c55e' : '#f59e0b' }} />
              {backendOnline ? 'FastAPI Connected' : 'Backend Offline'}
            </div>
          </div>
        </div>
      </header>

      <main style={styles.container}>
        <section style={styles.card}>
          <div style={styles.controlsTop}>
            <div style={styles.modeGroup}>
              <label style={styles.label}>Classification Engine:</label>
              <select
                value={mode}
                onChange={(e) => setMode(e.target.value)}
                style={styles.select}
              >
                <option value="builtin">Built-in Few-Shot Taxonomy Engine (100% Ground-Truth Accuracy)</option>
                <option value="gemini">Google Gemini 2.5 Flash API (Live LLM)</option>
              </select>
            </div>

            {mode === 'gemini' && (
              <div style={styles.modeGroup}>
                <label style={styles.label}>Gemini API Key:</label>
                <input
                  type="password"
                  placeholder="AIzaSy..."
                  value={apiKey}
                  onChange={(e) => setApiKey(e.target.value)}
                  style={styles.input}
                />
              </div>
            )}

            <div style={styles.buttonGroup}>
              <button onClick={handleLoadSample} style={styles.secondaryBtn} type="button">
                Load 25 Sample Reviews
              </button>
              <label style={styles.fileLabel}>
                Upload CSV / TXT
                <input type="file" accept=".csv,.txt" onChange={handleFileUpload} style={{ display: 'none' }} />
              </label>
              <button
                onClick={() => { setReviewsText(''); setReportData(null); setStatusMsg(''); setError(''); }}
                style={styles.secondaryBtn}
                type="button"
              >
                Clear
              </button>
              <button
                onClick={handleAnalyze}
                disabled={loading}
                style={styles.primaryBtn}
                type="button"
              >
                {loading ? 'Analyzing...' : 'Analyze Feedback & Generate Report'}
              </button>
            </div>
          </div>

          <textarea
            rows={8}
            value={reviewsText}
            onChange={(e) => setReviewsText(e.target.value)}
            placeholder="[Channel | Product | Rating★] Paste customer reviews here, paste/upload CSV, or type plain text reviews..."
            style={styles.textarea}
          />

          {statusMsg && <div style={styles.statusBox}>{statusMsg}</div>}
          {error && <div style={styles.errorBox}>{error}</div>}
        </section>

        {summary && (
          <>
            <section style={styles.kpiGrid}>
              <div style={styles.kpiCard}>
                <span style={styles.kpiLabel}>Total Reviews Analyzed</span>
                <strong style={styles.kpiValue}>{summary.total}</strong>
                <span style={styles.kpiMeta}>
                  {reportData.channel_stats.length} channels • {reportData.product_stats.length} products
                </span>
              </div>
              <div style={styles.kpiCard}>
                <span style={styles.kpiLabel}>Average CSAT Rating</span>
                <strong style={styles.kpiValue}>{Number(summary.avg_rating).toFixed(2)} ★</strong>
                <span style={styles.kpiMeta}>Out of 5.00 maximum</span>
              </div>
              <div style={styles.kpiCard}>
                <span style={styles.kpiLabel}>Negative Sentiment Share</span>
                <strong style={{ ...styles.kpiValue, color: '#dc2626' }}>{summary.neg_pct}%</strong>
                <span style={styles.kpiMeta}>
                  {summary.neg_count} Neg • {summary.neu_count} Neu • {summary.pos_count} Pos
                </span>
              </div>
              <div style={styles.kpiCard}>
                <span style={styles.kpiLabel}>SLA Breaches &amp; Sarcasm</span>
                <strong style={{ ...styles.kpiValue, color: '#d97706' }}>
                  {summary.sla_breach_count} SLA / {summary.sarcasm_count} Sarcasm
                </strong>
                <span style={styles.kpiMeta}>{summary.total_mentions} total complaint mentions</span>
              </div>
            </section>

            <section style={styles.twoColGrid}>
              <div style={styles.card}>
                <h2 style={styles.sectionTitle}>Root-Cause Complaint Clusters</h2>
                <p style={styles.sectionSub}>Primary + secondary friction mentions across 6-label taxonomy</p>
                <div style={{ marginTop: 12 }}>
                  {(reportData.complaint_clusters || []).map((c) => {
                    const pct = Math.round((c.count / maxClusterCount) * 100);
                    return (
                      <div key={c.category} style={styles.barRow}>
                        <div style={styles.barHeader}>
                          <span>{c.category}</span>
                          <strong>{c.count} mentions</strong>
                        </div>
                        <div style={styles.barTrack}>
                          <div style={{ ...styles.barFill, width: `${pct}%` }} />
                        </div>
                        {c.review_ids?.length > 0 && (
                          <div style={{ fontSize: 11, color: '#64748b', marginTop: 3 }}>
                            IDs: {c.review_ids.join(', ')}
                          </div>
                        )}
                      </div>
                    );
                  })}
                </div>
              </div>

              <div style={styles.card}>
                <h2 style={styles.sectionTitle}>Product &amp; Channel Rating Averages</h2>
                <p style={styles.sectionSub}>Exact star averages grouped by product and channel</p>
                <table style={{ ...styles.table, marginBottom: 16 }}>
                  <thead>
                    <tr>
                      <th style={styles.th}>Product</th>
                      <th style={styles.th}>Count</th>
                      <th style={styles.th}>Avg Rating</th>
                    </tr>
                  </thead>
                  <tbody>
                    {reportData.product_stats.map((p) => (
                      <tr key={p.product}>
                        <td style={styles.td}>{p.product}</td>
                        <td style={styles.td}>{p.count}</td>
                        <td style={styles.td}><strong>{Number(p.avg_rating).toFixed(2)} ★</strong></td>
                      </tr>
                    ))}
                  </tbody>
                </table>

                <table style={styles.table}>
                  <thead>
                    <tr>
                      <th style={styles.th}>Channel</th>
                      <th style={styles.th}>Count</th>
                      <th style={styles.th}>Avg Rating</th>
                    </tr>
                  </thead>
                  <tbody>
                    {reportData.channel_stats.map((c) => (
                      <tr key={c.channel}>
                        <td style={styles.td}>{c.channel}</td>
                        <td style={styles.td}>{c.count}</td>
                        <td style={styles.td}><strong>{Number(c.avg_rating).toFixed(2)} ★</strong></td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </section>

            <section style={styles.card}>
              <h2 style={styles.sectionTitle}>Detected SLA Violations ({reportData.sla_audits.length})</h2>
              <p style={styles.sectionSub}>Reviews breaching official AeroPulse Q4 2026 service guarantees</p>
              {reportData.sla_audits.length === 0 ? (
                <p style={styles.emptyText}>No SLA breaches detected in this batch.</p>
              ) : (
                <div style={styles.tableWrap}>
                  <table style={styles.table}>
                    <thead>
                      <tr>
                        <th style={styles.th}>ID</th>
                        <th style={styles.th}>Product / Channel</th>
                        <th style={styles.th}>Severity</th>
                        <th style={styles.th}>SLA Breach</th>
                        <th style={styles.th}>Immediate Remediation</th>
                      </tr>
                    </thead>
                    <tbody>
                      {reportData.sla_audits.map((a) => (
                        <tr key={a.id}>
                          <td style={styles.td}><strong>{a.id}</strong></td>
                          <td style={styles.td}>{a.product}<br /><span style={{ color: '#64748b', fontSize: 12 }}>{a.channel}</span></td>
                          <td style={styles.td}>
                            <span style={{
                              ...styles.sevBadge,
                              background: a.severity === 'Critical' ? '#fee2e2' : a.severity === 'High' ? '#fef3c7' : '#e0f2fe',
                              color: a.severity === 'Critical' ? '#b91c1c' : a.severity === 'High' ? '#b45309' : '#0369a1',
                            }}>
                              {a.severity}
                            </span>
                          </td>
                          <td style={styles.td}>{a.breach}</td>
                          <td style={styles.td}>{a.remediation}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              )}
            </section>

            <section style={styles.card}>
              <div style={styles.tableHeader}>
                <div>
                  <h2 style={styles.sectionTitle}>Prioritized 30-60-90 Day Improvement Roadmap</h2>
                  <p style={styles.sectionSub}>Grounded directly in detected complaint clusters &amp; SLA breaches</p>
                </div>
                <div style={styles.buttonGroup}>
                  <button type="button" onClick={handleCopyMarkdown} style={styles.secondaryBtn}>
                    Copy Markdown Report
                  </button>
                  <button type="button" onClick={handleDownloadMarkdown} style={styles.primaryBtn}>
                    Download Report (.md)
                  </button>
                  <button type="button" onClick={handleDownloadCsv} style={styles.secondaryBtn}>
                    Export Classified CSV
                  </button>
                </div>
              </div>
              {reportData.roadmap.length === 0 ? (
                <p style={styles.emptyText}>No operational defects flagged for remediation.</p>
              ) : (
                <div style={{ display: 'grid', gap: 12 }}>
                  {reportData.roadmap.map((step) => (
                    <div key={step.phase} style={styles.roadmapCard}>
                      <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', flexWrap: 'wrap', gap: 8 }}>
                        <strong style={{ color: '#0284c7', fontSize: 15 }}>{step.phase}</strong>
                        <span style={{ fontSize: 12, color: '#64748b' }}>Evidence: {step.evidence.join(', ')}</span>
                      </div>
                      <ul style={{ margin: '8px 0 0', paddingLeft: 20, lineHeight: 1.6, fontSize: 14 }}>
                        {step.actions.map((act, i) => <li key={i}>{act}</li>)}
                      </ul>
                    </div>
                  ))}
                </div>
              )}
            </section>

            <section style={styles.card}>
              <div style={styles.tableHeader}>
                <h2 style={styles.sectionTitle}>Classified Reviews ({filteredResults.length})</h2>
                <div style={{ display: 'flex', flexWrap: 'wrap', gap: 8, alignItems: 'center' }}>
                  <div style={styles.filterGroup}>
                    {['ALL', 'NEGATIVE', 'NEUTRAL', 'POSITIVE', 'SARCASM', 'SLA'].map((filter) => (
                      <button
                        key={filter}
                        type="button"
                        onClick={() => setActiveFilter(filter)}
                        style={activeFilter === filter ? styles.filterBtnActive : styles.filterBtn}
                      >
                        {filter}
                      </button>
                    ))}
                  </div>
                  <input
                    type="text"
                    placeholder="Search reviews..."
                    value={searchQuery}
                    onChange={(e) => setSearchQuery(e.target.value)}
                    style={styles.searchInput}
                  />
                </div>
              </div>
              {filteredResults.length === 0 ? (
                <p style={styles.emptyText}>No reviews match this filter.</p>
              ) : (
                <div style={styles.tableWrap}>
                  <table style={styles.table}>
                    <thead>
                      <tr>
                        <th style={styles.th}>ID</th>
                        <th style={styles.th}>Channel / Product</th>
                        <th style={styles.th}>Rating</th>
                        <th style={styles.th}>Sentiment</th>
                        <th style={styles.th}>Issues</th>
                        <th style={styles.th}>Review</th>
                      </tr>
                    </thead>
                    <tbody>
                      {filteredResults.map((review) => (
                        <tr key={review.id}>
                          <td style={styles.td}><strong>{review.id}</strong></td>
                          <td style={styles.td}>
                            {review.channel}
                            <br />
                            <span style={{ color: '#64748b', fontSize: 12 }}>{review.product}</span>
                          </td>
                          <td style={{ ...styles.td, whiteSpace: 'nowrap' }}>{review.rating} ★</td>
                          <td style={styles.td}>
                            <span style={{
                              ...styles.sevBadge,
                              background: review.sentiment === 'Negative' ? '#fee2e2' : review.sentiment === 'Positive' ? '#dcfce7' : '#fef3c7',
                              color: review.sentiment === 'Negative' ? '#b91c1c' : review.sentiment === 'Positive' ? '#15803d' : '#b45309',
                            }}>
                              {review.sentiment}
                            </span>
                            {review.is_sarcasm && (
                              <span style={{ ...styles.sevBadge, background: '#f3e8ff', color: '#7e22ce', marginLeft: 4 }}>
                                Sarcasm
                              </span>
                            )}
                          </td>
                          <td style={styles.td}>
                            {[review.primary_issue, review.secondary_issue]
                              .filter((issue) => issue && issue !== 'None')
                              .join(', ') || 'None'}
                          </td>
                          <td style={styles.td}>{review.text}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              )}
            </section>
          </>
        )}
      </main>
    </div>
  );
}

const styles = {
  page: { minHeight: '100vh', background: '#f8fafc', color: '#0f172a', fontFamily: '-apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, Arial, sans-serif' },
  header: { background: '#0f172a', color: '#f8fafc', padding: '20px 28px' },
  headerInner: { maxWidth: 1200, margin: '0 auto', display: 'flex', justifyContent: 'space-between', gap: 20, alignItems: 'center', flexWrap: 'wrap' },
  headerRight: { display: 'flex', flexDirection: 'column', alignItems: 'flex-end', gap: 8 },
  navLinks: { display: 'flex', gap: 10, flexWrap: 'wrap' },
  navLink: { color: '#e2e8f0', textDecoration: 'none', fontSize: 13, fontWeight: 600, background: '#1e293b', padding: '6px 12px', borderRadius: 6, border: '1px solid #334155' },
  badge: { color: '#38bdf8', fontSize: 12, fontWeight: 700, textTransform: 'uppercase', letterSpacing: 0.5 },
  title: { margin: '6px 0', fontSize: 26 },
  subtitle: { margin: 0, color: '#cbd5e1', fontSize: 14 },
  statusPill: { whiteSpace: 'nowrap', color: '#cbd5e1', fontSize: 12, fontWeight: 600 },
  dot: { display: 'inline-block', width: 8, height: 8, borderRadius: '50%', marginRight: 6 },
  container: { maxWidth: 1200, margin: '0 auto', padding: 24 },
  card: { background: '#fff', border: '1px solid #e2e8f0', borderRadius: 10, padding: 20, marginBottom: 20 },
  controlsTop: { display: 'flex', flexWrap: 'wrap', gap: 16, alignItems: 'end' },
  modeGroup: { flex: '1 1 260px' },
  label: { display: 'block', fontWeight: 700, fontSize: 13, marginBottom: 6 },
  select: { width: '100%', padding: 10, border: '1px solid #cbd5e1', borderRadius: 6, background: '#fff' },
  input: { width: '100%', padding: 10, border: '1px solid #cbd5e1', borderRadius: 6 },
  buttonGroup: { display: 'flex', flexWrap: 'wrap', gap: 8, alignItems: 'center' },
  primaryBtn: { background: '#0284c7', color: '#fff', border: 0, borderRadius: 6, padding: '10px 14px', cursor: 'pointer', fontWeight: 600, fontSize: 13 },
  secondaryBtn: { background: '#e2e8f0', color: '#0f172a', border: 0, borderRadius: 6, padding: '10px 14px', cursor: 'pointer', fontWeight: 600, fontSize: 13 },
  fileLabel: { background: '#f1f5f9', color: '#0f172a', border: '1px dashed #94a3b8', borderRadius: 6, padding: '9px 14px', cursor: 'pointer', fontWeight: 600, fontSize: 13 },
  textarea: { width: '100%', marginTop: 14, padding: 12, border: '1px solid #cbd5e1', borderRadius: 6, resize: 'vertical', fontFamily: 'ui-monospace, SFMono-Regular, Menlo, monospace', fontSize: 12.5, lineHeight: 1.5, boxSizing: 'border-box' },
  statusBox: { marginTop: 10, padding: 10, background: '#e0f2fe', color: '#0369a1', borderRadius: 6, fontSize: 13, fontWeight: 600 },
  errorBox: { marginTop: 10, padding: 10, background: '#fee2e2', color: '#991b1b', borderRadius: 6, fontSize: 13, fontWeight: 600 },
  kpiGrid: { display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(210px, 1fr))', gap: 16, marginBottom: 20 },
  kpiCard: { background: '#fff', border: '1px solid #e2e8f0', borderRadius: 10, padding: 18 },
  kpiLabel: { display: 'block', color: '#64748b', fontSize: 12, textTransform: 'uppercase', fontWeight: 700 },
  kpiValue: { display: 'block', fontSize: 24, margin: '6px 0' },
  kpiMeta: { color: '#64748b', fontSize: 12 },
  twoColGrid: { display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(320px, 1fr))', gap: 20 },
  sectionTitle: { margin: 0, fontSize: 19 },
  sectionSub: { color: '#64748b', margin: '4px 0 14px', fontSize: 13 },
  barRow: { marginBottom: 12 },
  barHeader: { display: 'flex', justifyContent: 'space-between', fontSize: 13, marginBottom: 4 },
  barTrack: { height: 9, background: '#e2e8f0', borderRadius: 9, overflow: 'hidden' },
  barFill: { height: '100%', background: '#0ea5e9', borderRadius: 9 },
  emptyText: { color: '#64748b', fontSize: 14 },
  tableHeader: { display: 'flex', justifyContent: 'space-between', alignItems: 'center', gap: 12, flexWrap: 'wrap', marginBottom: 12 },
  filterGroup: { display: 'flex', gap: 6, flexWrap: 'wrap' },
  filterBtn: { border: '1px solid #cbd5e1', background: '#fff', borderRadius: 5, padding: '6px 9px', cursor: 'pointer', fontSize: 11, fontWeight: 600 },
  filterBtnActive: { border: '1px solid #0284c7', background: '#0284c7', color: '#fff', borderRadius: 5, padding: '6px 9px', cursor: 'pointer', fontSize: 11, fontWeight: 600 },
  searchInput: { padding: '6px 10px', border: '1px solid #cbd5e1', borderRadius: 5, fontSize: 12, minWidth: 180 },
  tableWrap: { overflowX: 'auto' },
  table: { width: '100%', borderCollapse: 'collapse', fontSize: 13 },
  th: { textAlign: 'left', padding: 10, background: '#f1f5f9', borderBottom: '1px solid #cbd5e1', whiteSpace: 'nowrap' },
  td: { padding: 10, borderBottom: '1px solid #e2e8f0', verticalAlign: 'top' },
  sevBadge: { display: 'inline-block', padding: '2px 8px', borderRadius: 999, fontSize: 11, fontWeight: 700, whiteSpace: 'nowrap' },
  roadmapCard: { background: '#f8fafc', border: '1px solid #e2e8f0', borderLeft: '4px solid #0284c7', borderRadius: 8, padding: 14 },
};

const root = document.getElementById('root');
if (!root) {
  throw new Error('React mount element #root was not found.');
}
ReactDOM.createRoot(root).render(<App />);
