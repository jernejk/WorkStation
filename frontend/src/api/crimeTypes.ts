export type AuthorClass = "customer" | "partner" | "internal" | "microsoft" | "unknown";
export type CrimeSource = "mail" | "chat" | "engage" | "recap" | "event" | "file";

export interface CrimeVariantCount {
  variant: string;
  count: number;
}

export interface CrimeSummary {
  total: number;
  people: number;
  products: number;
  worst_product: string | null;
  dictionary: { source: "live" | "cached" | "bundled"; fetched_at: string | null; terms: number };
  /** Earliest collected message; crimes older than this can't have been found. */
  coverage_from?: string | null;
  by_product: { product: string; anchor: string; count: number; variants: CrimeVariantCount[] }[];
  by_class: { author_class: AuthorClass; count: number }[];
  by_week: ({ week: string } & Record<AuthorClass, number>)[];
  by_source: { source: CrimeSource; count: number }[];
}

export interface CrimeOffender {
  name: string;
  email: string | null;
  author_class: AuthorClass;
  domain: string | null;
  count: number;
  mentions: number;
  messages: number;
  favourite: { product: string; variant: string; count: number };
  crimes: { product: string; variant: string; count: number }[];
  products: number;
  last_ts: string;
}

export interface Crime {
  id: number;
  ts: string;
  product: string;
  anchor: string;
  variant: string;
  times: number;
  snippet: string;
  author_name: string | null;
  author_email: string | null;
  author_class: AuthorClass;
  source: CrimeSource;
  thread_key: string | null;
  project: string | null;
  web_url: string | null;
  correction_url: string;
}

export interface RescanResult {
  crimes_found?: number;
  scanned?: { item: number; event: number; file: number };
  terms?: number;
  total?: number;
}

