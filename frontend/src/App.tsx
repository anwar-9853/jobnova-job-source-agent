import { useState } from "react";
import { LayoutDashboard, Search, BriefcaseBusiness, Building2, ChevronRight, Sparkles, Bell, ArrowRight, ArrowUpRight, Link2, Globe2, CheckCircle2, ShieldCheck, Target } from "lucide-react";

type Job = {
  job_title?: string;
  company_name?: string;
  location?: string;
  application_url?: string;
  ats_provider?: string;
  [key: string]: unknown;
};

type Result = {
  success?: boolean;
  message?: string;
  job_title?: string;
  company_name?: string;
  company_website?: string;
  careers_url?: string;
  total_jobs?: number;
  jobs?: Job[];
  original_job?: Record<string, unknown>;
  original_job_match?: Record<string, unknown>;
  listing_discovery_method?: string;
  processing_time_seconds?: number;
  failed_stage?: string;
  error?: string;
  [key: string]: unknown;
};

const navItems = [
  { icon: LayoutDashboard, label: "Overview" },
  { icon: Search, label: "Job Discovery" },
  { icon: BriefcaseBusiness, label: "Job Matches" },
  { icon: Building2, label: "Companies" },
];

function App() {
  const [active, setActive] = useState("Overview");
  const [url, setUrl] = useState("");
  const [loading, setLoading] = useState(false);
  const [result, setResult] = useState<Result | null>(null);
  const [error, setError] = useState("");
  const [andreaLoading, setAndreaLoading] = useState(false);
  const [andreaError, setAndreaError] = useState("");
  const [andreaUrl, setAndreaUrl] = useState("");

  async function discoverJob(e: React.FormEvent) {
    e.preventDefault();
    if (!url.trim()) return;

    setLoading(true);
    setError("");
    setResult(null);

    try {
      const response = await fetch("/api/v1/jobs/source", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ linkedin_url: url.trim() }),
      });

      const raw = await response.text();

      let data: Result;

      try {
        data = JSON.parse(raw) as Result;
      } catch {
        throw new Error(
          `Backend returned an invalid or empty response (HTTP ${response.status}). Response: ${raw.slice(0, 500) || "[empty response]"}`
        );
      }

      if (!response.ok) {
        throw new Error(
          data.error || data.message || `Request failed (${response.status})`
        );
      }

      if (data.success === false) {
        throw new Error(data.error || data.message || "Job discovery failed.");
      }

      setResult(data);
    } catch (err) {
      setError(
        err instanceof Error
          ? err.message
          : "Unable to connect to the Jobnova API."
      );
    } finally {
      setLoading(false);
    }
  }

  async function startAndrea() {
    if (andreaLoading) return;

    setAndreaLoading(true);
    setAndreaError("");

    try {
      const response = await fetch("/api/v1/tavus/conversation", {
        method: "POST",
      });

      const data = await response.json();

      if (!response.ok) {
        throw new Error(
          data.detail || data.error || data.message || `Andrea connection failed (${response.status})`
        );
      }

      const conversation = data.conversation ?? data;
      const conversationUrl =
        conversation.conversation_url ?? conversation.url;

      if (!conversationUrl) {
        throw new Error("Tavus did not return a conversation URL.");
      }

      setAndreaUrl(conversationUrl);
    } catch (err) {
      setAndreaError(
        err instanceof Error ? err.message : "Could not connect to Andrea."
      );
    } finally {
      setAndreaLoading(false);
    }
  }

  const jobs = Array.isArray(result?.jobs) ? result.jobs : [];
  const original = result?.original_job || {};
  const match = result?.original_job_match || {};

  return (
    <div className="app-shell">
      <aside className="sidebar">
        <div className="brand">
          <div className="brand-icon">J</div>
          <span>jobnova<span className="brand-dot">.</span></span>
        </div>

        <div className="workspace-label">WORKSPACE</div>
        <nav>
          {navItems.map((item) => (
            <button
              key={item.label}
              className={`nav-item ${active === item.label ? "active" : ""}`}
              onClick={() => setActive(item.label)}
            >
              <span className="nav-icon"><item.icon size={18} /></span>
              {item.label}
              {item.label === "Job Discovery" && (
                <span className="nav-arrow"><ChevronRight size={16} /></span>
              )}
            </button>
          ))}
        </nav>

        <div className="sidebar-bottom">
          <div className="ai-card" onClick={startAndrea} role="button" tabIndex={0} onKeyDown={(e) => { if (e.key === "Enter" || e.key === " ") startAndrea(); }}>
            <div className="ai-orb"><Sparkles size={21} /></div>
            <div>
              <strong>{andreaLoading ? "Connecting to Andrea..." : "Meet Andrea"}</strong>
              <p>Your AI career assistant</p>
            </div>
            <span className="online-dot" />
          </div>
          <div className="profile">
            <div className="avatar">AB</div>
            <div className="profile-info">
              <strong>My Workspace</strong>
              <span>Personal account</span>
            </div>
            <span className="more">···</span>
          </div>
        </div>
      </aside>

      <main className="main-area">
        <header className="topbar">
          <div className="breadcrumb">
            Workspace <span>/</span> <strong>{active}</strong>
          </div>
          <div className="topbar-right">
            <span className="system-status"><i /> System ready</span>
            <button className="icon-button" aria-label="Notifications"><Bell size={18} /></button>
            <div className="avatar small">AB</div>
          </div>
        </header>

        <div className="content">
          <section className="welcome-row">
            <div>
              <div className="eyebrow">YOUR INTELLIGENT CAREER WORKSPACE</div>
              <h1>Discover opportunities<span>.</span></h1>
              <p className="subtitle">
                Find jobs, verify employers, and uncover opportunities beyond the job boards.
              </p>
            </div>
            <div className="date-chip"><Sparkles size={15} /> &nbsp; AI-powered discovery</div>
          </section>

          <section className="hero-panel">
            <div className="hero-copy">
              <div className="hero-label"><span /> JOB SOURCE INTELLIGENCE</div>
              <h2>One job link.<br /><em>Deeper intelligence.</em></h2>
              <p>
                Submit a LinkedIn job URL. Jobnova discovers the company's
                official website, career page, ATS, and available vacancies.
              </p>
              <div className="hero-points">
                <span><Building2 size={15} /> Company discovery</span>
                <span><ShieldCheck size={15} /> ATS detection</span>
                <span><Target size={15} /> Job matching</span>
              </div>
            </div>
            <div className="hero-graphic">
              <div className="orbit orbit-one" />
              <div className="orbit orbit-two" />
              <div className="graphic-core">J<span><Sparkles size={18} /></span></div>
              <div className="float-card float-top">
                <span className="float-icon purple"><Search size={17} /></span>
                <div><strong>Job discovery</strong><small>Finding opportunities</small></div>
                <b><CheckCircle2 size={16} /></b>
              </div>
              <div className="float-card float-bottom">
                <span className="float-icon green"><ShieldCheck size={17} /></span>
                <div><strong>Employer intelligence</strong><small>Verification workflow</small></div>
                <b><CheckCircle2 size={16} /></b>
              </div>
            </div>
          </section>

          <section className="discovery-section">
            <div className="section-heading">
              <div>
                <h2>Start a discovery</h2>
                <p>Paste a public LinkedIn job listing URL to get started.</p>
              </div>
              <span className="step-indicator">STEP 01 / 01</span>
            </div>

            <form className="url-form" onSubmit={discoverJob}>
              <div className="url-input-wrap">
                <span className="link-symbol"><Link2 size={18} /></span>
                <input
                  value={url}
                  onChange={(e) => setUrl(e.target.value)}
                  placeholder="https://www.linkedin.com/jobs/view/..."
                  aria-label="LinkedIn job URL"
                />
                {url && (
                  <button type="button" className="clear-btn" onClick={() => setUrl("")}>×</button>
                )}
              </div>
              <button className="discover-btn" disabled={loading || !url.trim()}>
                {loading ? <><span className="spinner" /> Analyzing...</> : <>Discover job <ArrowRight size={17} /></>}
              </button>
            </form>

            <div className="form-foot">
              <span><Globe2 size={15} /> Supports public LinkedIn job listings</span>
              <span>Your search is processed securely</span>
            </div>

            {loading && (
              <div className="loading-panel">
                <div className="loading-line" />
                <div className="loading-text">
                  <span className="spinner dark" />
                  <div><strong>Analyzing your job listing</strong><p>Discovering company information and career opportunities...</p></div>
                </div>
              </div>
            )}

            {error && (
              <div className="error-panel">
                <strong>Discovery could not be completed</strong>
                <p>{error}</p>
                <small>Check that your FastAPI backend is running on port 8001.</small>
              </div>
            )}
          </section>

          {result && (
            <section className="results-section">
              <div className="section-heading">
                <div>
                  <h2>Discovery results</h2>
                  <p>{result.message || "The pipeline returned a response."}</p>
                </div>
                <span className="result-badge"><CheckCircle2 size={15} /> Analysis returned</span>
              </div>

              <div className="stats-grid">
                <div className="stat-card"><span>VACANCIES DISCOVERED</span><strong>{result.total_jobs ?? jobs.length}</strong><small>Listings extracted</small></div>
                <div className="stat-card"><span>COMPANY</span><strong className="stat-company">{result.company_name || String(original.company_name || "—")}</strong><small>Identified employer</small></div>
                <div className="stat-card"><span>PROCESSING TIME</span><strong>{result.processing_time_seconds != null ? `${Number(result.processing_time_seconds).toFixed(1)}s` : "—"}</strong><small>Pipeline duration</small></div>
              </div>

              <div className="result-card">
                <h3>Original job</h3>
                <div className="original-job">
                  <div className="company-logo">{String(original.company_name || result.company_name || "J").charAt(0)}</div>
                  <div className="original-info">
                    <strong>{String(original.job_title || result.job_title || "Job listing")}</strong>
                    <span>{String(original.company_name || result.company_name || "Company not identified")}</span>
                    <small>{String(original.location || "Location not available")}</small>
                  </div>
                </div>
                <div className="result-links">
                  {result.company_website && <a href={result.company_website} target="_blank" rel="noreferrer">Company website <ArrowUpRight size={14} /></a>}
                  {result.careers_url && <a href={result.careers_url} target="_blank" rel="noreferrer">Career page <ArrowUpRight size={14} /></a>}
                </div>
                <div className="match-summary">
                  <span>Original job match</span>
                  <strong>{String(match.status || match.match_status || "Not determined")}</strong>
                </div>
              </div>

              <div className="result-card jobs-card">
                <div className="jobs-heading"><div><h3>Discovered vacancies</h3><p>Jobs retrieved from the company's career source.</p></div><span>{jobs.length} listings</span></div>
                {jobs.length === 0 ? (
                  <div className="empty-state">No vacancies were returned by the extraction pipeline.</div>
                ) : jobs.map((job, index) => (
                  <div className="job-row" key={String(job.job_id || job.application_url || index)}>
                    <div className="job-mini-logo">{String(job.company_name || "J").charAt(0)}</div>
                    <div className="job-mini-info">
                      <strong>{job.job_title || "Untitled position"}</strong>
                      <span>{job.company_name || result.company_name || "Company"} · {job.location || "Location not specified"}</span>
                    </div>
                    <span className="ats-tag">{job.ats_provider || "Career site"}</span>
                    {job.application_url && <a href={job.application_url} target="_blank" rel="noreferrer" className="apply-link">View <ArrowUpRight size={14} /></a>}
                  </div>
                ))}
              </div>
            </section>
          )}

          <section className="bottom-grid">
            <div className="feature-card">
              <div className="feature-icon purple-bg"><Search size={21} /></div>
              <div><h3>Beyond job boards</h3><p>Find opportunities directly from company career pages and ATS platforms.</p></div>
              <span className="feature-arrow"><ArrowRight size={18} /></span>
            </div>
            <div className="feature-card">
              <div className="feature-icon green-bg"><ShieldCheck size={21} /></div>
              <div><h3>Employer intelligence</h3><p>Trace job listings back to their source and distinguish hiring employers.</p></div>
              <span className="feature-arrow"><ArrowRight size={18} /></span>
            </div>
          </section>

          <footer>© 2026 Jobnova <span>Intelligent career discovery, reimagined.</span></footer>
        </div>
        {andreaError && (
          <div style={{ position: "fixed", bottom: 24, right: 24, zIndex: 1100, background: "#7f1d1d", color: "white", padding: 16, borderRadius: 12, maxWidth: 380 }}>
            <strong>Andrea could not connect</strong>
            <p>{andreaError}</p>
            <button onClick={() => setAndreaError("")}>Dismiss</button>
          </div>
        )}

        {andreaUrl && (
          <div style={{ position: "fixed", inset: 0, zIndex: 1000, background: "rgba(10, 12, 25, 0.85)", display: "flex", alignItems: "center", justifyContent: "center", padding: 20 }}>
            <div style={{ width: "min(100%, 1000px)", height: "min(760px, 90vh)", background: "#111827", borderRadius: 18, overflow: "hidden", display: "flex", flexDirection: "column" }}>
              <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", padding: "14px 20px", color: "white" }}>
                <div>
                  <strong>Meet Andrea</strong>
                  <div style={{ fontSize: 12, opacity: 0.7 }}>Your AI career assistant</div>
                </div>
                <button onClick={() => setAndreaUrl("")} style={{ padding: "8px 14px", cursor: "pointer" }}>Close ×</button>
              </div>
              <iframe
                src={andreaUrl}
                title="Andrea AI career assistant"
                allow="camera; microphone; autoplay; fullscreen"
                style={{ width: "100%", flex: 1, border: 0, background: "#000" }}
              />
            </div>
          </div>
        )}
      </main>
    </div>
  );
}

export default App;





