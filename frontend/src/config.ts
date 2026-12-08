// Runtime settings. The deploy workflow writes config.json next to index.html from the
// CDK stack outputs, so one build works for every environment.
export interface AppConfig {
  region: string;
  /** Base URL of the REST API, e.g. https://<distribution>/v1. */
  apiBaseUrl: string;
  /** wss://<id>.execute-api.<region>.amazonaws.com/notifications */
  websocketUrl: string;
  userPoolId: string;
  userPoolClientId: string;
  /** Hosted UI base URL, e.g. https://<prefix>.auth.<region>.amazoncognito.com */
  cognitoDomain: string;
}

const KEYS: (keyof AppConfig)[] = ["region", "apiBaseUrl", "websocketUrl", "userPoolId", "userPoolClientId", "cognitoDomain"];

export function parseConfig(raw: unknown): AppConfig {
  if (!raw || typeof raw !== "object") throw new Error("config.json is not an object");
  const record = raw as Record<string, unknown>;
  const missing = KEYS.filter((key) => typeof record[key] !== "string" || !(record[key] as string).trim());
  if (missing.length) throw new Error(`config.json is missing: ${missing.join(", ")}`);
  return Object.fromEntries(KEYS.map((key) => [key, (record[key] as string).trim()])) as unknown as AppConfig;
}

export async function loadConfig(fetchImpl: typeof fetch = (...a) => fetch(...a)): Promise<AppConfig> {
  const res = await fetchImpl("/config.json", { cache: "no-store" });
  if (!res.ok) throw new Error(`config.json could not be loaded (${res.status})`);
  return parseConfig(await res.json());
}

/** Fixed settings for the mock build (`npm run dev:mock`). Nothing here points at AWS. */
export const MOCK_CONFIG: AppConfig = {
  region: "us-east-1",
  apiBaseUrl: "https://api.mock.local/v1",
  websocketUrl: "wss://ws.mock.local/notifications",
  userPoolId: "us-east-1_mock",
  userPoolClientId: "mockclient",
  cognitoDomain: "https://mock.auth.local",
};
