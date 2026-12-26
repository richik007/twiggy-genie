// Every call to the Python server goes through this file.

const BROWSER_STORAGE_KEY_FOR_TOKEN = "twiggy_token";

export const readSavedLoginToken = () => localStorage.getItem(BROWSER_STORAGE_KEY_FOR_TOKEN);
export const saveLoginToken = (token: string) => localStorage.setItem(BROWSER_STORAGE_KEY_FOR_TOKEN, token);
export const forgetLoginToken = () => localStorage.removeItem(BROWSER_STORAGE_KEY_FOR_TOKEN);

type RequestOptions = { method?: string; body?: unknown; signal?: AbortSignal };

export class ServerProblem extends Error {
  constructor(message: string, readonly httpStatus: number, readonly errorCode = "") {
    super(message);
  }
}

async function sendRequestWithLoginToken(path: string, { method = "GET", body, signal }: RequestOptions = {}) {
  const headers: Record<string, string> = { "Content-Type": "application/json" };
  const token = readSavedLoginToken();
  if (token) headers.Authorization = `Bearer ${token}`;
  const response = await fetch(path, { method, headers, signal, body: body ? JSON.stringify(body) : undefined });
  if (response.ok) return response;

  const problem = await response.json().catch(() => null);
  const firstInvalidField = problem?.detail?.[0]; // FastAPI's own validation errors look like this
  const message =
    problem?.error?.message ||
    (firstInvalidField && `${firstInvalidField.loc.at(-1)}: ${firstInvalidField.msg}`) ||
    "Twiggy's server did not answer properly. Try again in a moment.";
  throw new ServerProblem(message, response.status, problem?.error?.code);
}

export async function callApi<ExpectedAnswer>(path: string, options?: RequestOptions): Promise<ExpectedAnswer> {
  const response = await sendRequestWithLoginToken(path, options);
  return response.status === 204 ? (null as ExpectedAnswer) : response.json();
}

// Reads a Server-Sent Events answer piece by piece and calls handleEvent for each complete event.
// (The browser's EventSource can't send our Authorization header, so we read the stream ourselves.)
export async function streamEvents<OneEvent>(path: string, options: RequestOptions, handleEvent: (event: OneEvent) => void) {
  const response = await sendRequestWithLoginToken(path, options);
  const reader = response.body!.pipeThrough(new TextDecoderStream()).getReader();
  let unfinishedText = "";
  while (true) {
    const { done, value } = await reader.read();
    if (done) return;
    const completeEvents = (unfinishedText + value).split("\n\n");
    unfinishedText = completeEvents.pop()!;
    for (const eventText of completeEvents) {
      // Lines that start with ":" only keep the connection open.
      if (eventText.startsWith("data: ")) handleEvent(JSON.parse(eventText.slice("data: ".length)));
    }
  }
}
