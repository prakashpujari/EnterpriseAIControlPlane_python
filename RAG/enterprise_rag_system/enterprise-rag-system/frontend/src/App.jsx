import { useCallback, useEffect, useState } from "react";

// Backend base URL. Override at dev/build time with VITE_API_BASE_URL,
// e.g. VITE_API_BASE_URL=http://localhost:8000 npm run dev
const API_BASE = import.meta.env.VITE_API_BASE_URL || "http://localhost:8000";

const SAMPLE_QUESTIONS = [
  "How many days of annual leave do employees get?",
  "How many days of sick leave are available?",
  "How many days per week can employees work remotely?",
  "What expense amount needs prior approval?",
];

export default function App() {
  const [query, setQuery] = useState(SAMPLE_QUESTIONS[0]);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState(null);
  const [result, setResult] = useState(null); // {source, answer, sources, ms}
  const [health, setHealth] = useState(null); // {status, services, collection}
  const [healthError, setHealthError] = useState(null);

  const checkHealth = useCallback(async () => {
    setHealthError(null);
    try {
      const res = await fetch(`${API_BASE}/health`);
      if (!res.ok) throw new Error(`HTTP ${res.status}`);
      setHealth(await res.json());
    } catch (e) {
      setHealth(null);
      setHealthError(`Cannot reach API at ${API_BASE} (${e.message}). Is the backend running?`);
    }
  }, []);

  useEffect(() => {
    checkHealth();
  }, [checkHealth]);

  async function ask(q) {
    const question = (q ?? query).trim();
    if (!question || loading) return;
    setQuery(question);
    setLoading(true);
    setError(null);
    setResult(null);
    const started = performance.now();
    try {
      const res = await fetch(`${API_BASE}/query`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ query: question }),
      });
      const data = await res.json().catch(() => ({}));
      if (!res.ok) {
        throw new Error(data.detail || `HTTP ${res.status}`);
      }
      setResult({
        source: data.source, // "computed" | "cache"
        answer: data.result.answer,
        sources: data.result.sources || [],
        ms: Math.round(performance.now() - started),
      });
    } catch (e) {
      setError(
        e instanceof TypeError
          ? `Cannot reach API at ${API_BASE}. Start the backend: uvicorn src.main:app --port 8000`
          : e.message
      );
    } finally {
      setLoading(false);
    }
  }

  return (
    <main className="page">
      <header>
        <h1>Enterprise RAG — Test UI</h1>
        <div className="health">
          {health ? (
            <>
              <span className="dot ok" />
              <span>
                API healthy · Qdrant: {health.services?.qdrant} · Redis:{" "}
                {health.services?.redis} · collection: {health.collection}
              </span>
            </>
          ) : (
            <>
              <span className="dot bad" />
              <span>{healthError || "Checking API…"}</span>
            </>
          )}
          <button type="button" className="link" onClick={checkHealth}>
            re-check
          </button>
        </div>
      </header>

      <section className="card">
        <label htmlFor="question">Question</label>
        <div className="chips">
          {SAMPLE_QUESTIONS.map((s) => (
            <button
              key={s}
              type="button"
              className="chip"
              onClick={() => ask(s)}
              disabled={loading}
            >
              {s}
            </button>
          ))}
        </div>
        <textarea
          id="question"
          rows={3}
          value={query}
          onChange={(e) => setQuery(e.target.value)}
          onKeyDown={(e) => {
            if (e.key === "Enter" && (e.metaKey || e.ctrlKey)) ask();
          }}
          placeholder="Ask about the indexed documents…"
        />
        <button type="button" className="primary" onClick={() => ask()} disabled={loading || !query.trim()}>
          {loading ? "Asking…" : "Ask (Ctrl+Enter)"}
        </button>
      </section>

      {error && (
        <section className="card error" role="alert">
          <strong>Error:</strong> {error}
        </section>
      )}

      {result && (
        <section className="card">
          <div className="answer-head">
            <span className={`badge ${result.source === "cache" ? "cache" : "computed"}`}>
              {result.source}
            </span>
            <span className="muted">{result.ms} ms</span>
          </div>
          <p className="answer">{result.answer}</p>
          {result.sources.length > 0 && (
            <>
              <h2>Sources</h2>
              <ul className="sources">
                {result.sources.map((s, i) => (
                  <li key={i}>
                    {s.source} {s.page ? `(page ${s.page})` : ""}
                  </li>
                ))}
              </ul>
            </>
          )}
        </section>
      )}
    </main>
  );
}
