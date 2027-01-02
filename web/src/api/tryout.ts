type Step = { method: string; path: string; body: unknown };

const A_RECORD = /^\/api\/people\/\d+\/records\//;
let isOn = false;
let changes: Step[] = [];
let lastChange: Promise<unknown> = Promise.resolve();

export function keepChangesHere(isDemo: boolean) {
  isOn = isDemo;
  changes = [];
}

async function ask(request: Request): Promise<Response> {
  const { pathname, search, origin } = new URL(request.url);
  const isChange = request.method !== "GET" && A_RECORD.test(pathname);
  if (!isChange && changes.length === 0) return globalThis.fetch(request);
  const written = request.method === "GET" ? "" : await request.text();
  const then: Step = { method: request.method, path: pathname + search, body: written ? JSON.parse(written) : null };
  const answer = await globalThis.fetch(new Request(`${origin}/api/try`, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ changes, then }) }));
  if (isChange && answer.ok) changes = [...changes, then];
  return answer;
}

export function fetchFromApp(request: Request): Promise<Response> {
  if (!isOn) return globalThis.fetch(request);
  const answer = lastChange.then(() => ask(request));
  if (request.method !== "GET") lastChange = answer.catch(() => undefined);
  return answer;
}
