/** Mirrors backend `app/schemas/api_key.py` and `app/schemas/pricing.py`. */

export interface ApiKey {
  id: string;
  project_id: string;
  name: string;
  key_prefix: string;
  created_at: string;
  last_used_at: string | null;
  revoked_at: string | null;
}

/** Returned once, at creation. */
export interface ApiKeyCreated extends ApiKey {
  key: string;
}

export interface Pricing {
  id: string;
  project_id: string | null;
  scope: "project" | "global";
  provider: string;
  model: string;
  match_prefix: boolean;
  input_price_per_mtok: string;
  output_price_per_mtok: string;
  cached_input_price_per_mtok: string | null;
  version: number;
  effective_from: string;
  effective_to: string | null;
  source_note: string | null;
}

export interface PricingCreate {
  provider: string;
  model: string;
  match_prefix: boolean;
  input_price_per_mtok: string;
  output_price_per_mtok: string;
  cached_input_price_per_mtok?: string;
  effective_from?: string;
  source_note?: string;
}

export interface RecalculateResult {
  examined: number;
  estimated: number;
  no_usage: number;
  no_pricing: number;
  changed: number;
}
