type Step = { method: string; path: string; body: unknown };

const A_RECORD = /^\/api\/people\/\d+\/records\//;
let changes: Step[] | null = null;
let lastChange: Promise<unknown> = Promise.resolve();

export function keepChangesHere(isDemo: boolean) {
  changes = isDemo ? [] : null;
}

async function send(request: Request, kept: Step[]): Promise<Response> {
  const { pathname, search, origin } = new URL(request.url);
  const isChange = request.method !== "GET" && A_RECORD.test(pathname);
  if (!isChange && kept.length === 0) return globalThis.fetch(request);
  const written = await request.text();
  const ask: Step = { method: request.method, path: pathname + search, body: written ? JSON.parse(written) : null };
  const answer = await globalThis.fetch(new Request(`${origin}/api/try`, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ changes: kept, ask }) }));
  if (isChange && answer.ok) changes = [...kept, ask];
  return answer;
}

export function fetchFromApp(request: Request): Promise<Response> {
  if (!changes) return globalThis.fetch(request);
  const answer = lastChange.then(() => send(request, changes ?? []));
  if (request.method !== "GET") lastChange = answer.catch(() => undefined);
  return answer;
}
