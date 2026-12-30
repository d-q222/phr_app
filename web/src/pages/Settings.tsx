import { useState, type FormEvent } from "react";
import { api, send, type Schemas } from "../api/client";
import { useApp } from "../people";
import { messageOf, Notice, PageTitle } from "../ui";
import "./app-pages.css";

type Outcome = Schemas["Outcome"];

export function Settings() {
  const { ai, demo, reloadAi } = useApp();
  const [key, setKey] = useState("");
  const [outcome, setOutcome] = useState<Outcome | null>(null);
  const [busy, setBusy] = useState(false);

  async function attempt(action: () => Promise<Outcome>) {
    setBusy(true);
    setOutcome(null);
    try {
      setOutcome(await action());
    } catch (failure) {
      setOutcome({ ok: false, message: messageOf(failure) });
    }
    setBusy(false);
  }

  function save(event: FormEvent) {
    event.preventDefault();
    const entered = key;
    setKey("");
    void attempt(async () => {
      const saved = await send(api.PUT("/api/ai/key", { body: { api_key: entered } }));
      if (!saved.ok) return saved;
      try {
        await reloadAi();
      } catch {
        return { ok: true, message: `${saved.message} The settings shown here could not be refreshed.` };
      }
      return saved;
    });
  }

  const facts: [string, string][] = [
    ["Provider", ai.provider],
    ["Model", ai.model],
    ["Chat models", ai.chat_models.join(", ")],
    ["Maximum response tokens", String(ai.max_tokens)],
    ["Maximum AI context bytes", String(ai.context_bytes)],
    ["API key", ai.key_configured ? "Configured" : "Not configured"],
  ];
  return (
    <>
      <PageTitle title="AI settings">These apply to everyone on this computer.</PageTitle>
      {ai.replay && <Notice>AI replies are recorded samples. No AI provider is called.</Notice>}
      <dl className="facts">
        {facts.map(([label, value]) => (
          <div key={label}>
            <dt>{label}</dt>
            <dd>{value}</dd>
          </div>
        ))}
      </dl>
      {demo ? (
        <p className="quiet">These settings are read-only in the demo.</p>
      ) : (
        <section aria-label="API key">
          <h2>API key</h2>
          {outcome && (
            <Notice tone={outcome.ok ? "good" : "problem"}>
              {outcome.message}
              {outcome.detail && (
                <details>
                  <summary>Provider details</summary>
                  <p>{outcome.detail}</p>
                </details>
              )}
            </Notice>
          )}
          {ai.can_store_key ? (
            <form onSubmit={save} className="narrow">
              <div className="field">
                <label>
                  <span>Zhipu AI API key</span>
                  <input type="password" autoComplete="off" required maxLength={500} value={key} onChange={(event) => setKey(event.target.value)} />
                </label>
              </div>
              <button className="primary" disabled={busy}>
                Save API key
              </button>
            </form>
          ) : (
            <p>
              Saving a key here needs the macOS Keychain, which this computer does not have. Set the ZAI_API_KEY environment variable before starting the app instead.
            </p>
          )}
          <p className="spaced">
            <button disabled={busy} onClick={() => attempt(() => send(api.POST("/api/ai/test")))}>
              Test the key
            </button>
          </p>
        </section>
      )}
    </>
  );
}
