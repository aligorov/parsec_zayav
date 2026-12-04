export interface HealthData {
  status: string;
  database: string;
  workers: Array<{
    worker_name: string;
    status: string;
    last_seen_at: string | null;
    details: Record<string, unknown>;
  }>;
  dadata_usage: {
    suggest_count: number;
    clean_count: number;
    total: number;
  };
}

export interface OrderItem {
  id: string;
  row_guid: string;
  line_no: number;
  customer_inn: string | null;
  row_num_raw: string | null;
  document_number: string | null;
  transport_type: string | null;

  origin_raw_address: string | null;
  origin_normalized_address: string | null;
  origin_confidence: number | null;
  origin_source: string | null;
  origin_fias_id: string | null;
  origin_postal_code: string | null;
  origin_fias_details: Record<string, unknown>;
  origin_bsp_address: Record<string, unknown>;
  origin_issues: string[];

  departure_date: string | null;
  consignee: string | null;

  raw_address: string | null;
  normalized_address: string | null;
  address_confidence: number | null;
  dest_source: string | null;
  fias_id: string | null;
  dest_postal_code: string | null;
  dest_fias_details: Record<string, unknown>;
  bsp_address: Record<string, unknown>;
  dest_issues: string[];

  arrival_date: string | null;
  pallets: number | null;
  weight_kg: number | null;
  volume_m3: number | null;
  temperature_regime: string | null;
  cost: number | null;
  comment: string | null;

  article: string | null;
  name: string;
  unit: string | null;
  quantity: number | null;
  price: number | null;
  total: number | null;
  is_duplicate?: boolean;
  duplicate_of_order_id?: string | null;
}

export interface OrderSummary {
  id: string;
  order_guid: string;
  sync_seq: number;
  attachment_id: string;
  status: string;
  is_duplicate?: boolean;
  duplicate_of_order_id?: string | null;
  onec_status: string;
  onec_guid: string | null;
  onec_number: string | null;
  onec_error: string | null;
  order_number: string | null;
  order_date: string | null;
  sender_email: string | null;
  subject: string | null;
  counterparty_inn: string | null;
  counterparty_name: string | null;
  origin_raw_address: string | null;
  origin_normalized_address: string | null;
  origin_confidence: number;
  origin_fias_id: string | null;
  raw_address: string | null;
  normalized_address: string | null;
  address_confidence: number;
  address_source: string;
  fias_id: string | null;
  postal_code: string | null;
  origin_issues: string[];
  dest_issues: string[];
  items_count: number;
  created_at: string;
  updated_at: string;
}

export interface OrderDetail extends OrderSummary {
  profile_id: string | null;
  delivery_comment: string | null;
  cleaned_address: string | null;
  origin_source: string;
  origin_postal_code: string | null;
  origin_bsp_address: Record<string, unknown>;
  gar_object_id: number | null;
  oktmo: string | null;
  okato: string | null;
  fias_details: Record<string, unknown>;
  bsp_address: Record<string, unknown>;
  preview_data: {
    sheet_name?: string;
    source_kind?: string;
    headers?: string[];
    rows?: string[][];
    meta_lines?: string[];
    raw_grid?: string[][];
  };
  parse_warnings: string[];
  detected_format: string;
  filename: string;
  items: OrderItem[];
}

export interface AddressSuggest {
  value: string;
  short_value: string;
  fias_id: string | null;
  postal_code: string | null;
  oktmo: string | null;
  okato: string | null;
  fias_details: Record<string, unknown>;
  source: string;
}

export interface AddressCacheEntry {
  id: string;
  canonical_key: string;
  raw_sample: string;
  street_norm: string;
  house_norm: string;
  corpus_norm: string;
  building_norm: string;
  flat_norm: string;
  normalized_address: string;
  postal_code: string | null;
  fias_id: string | null;
  confidence: number;
  source: string;
  is_verified: boolean;
  hit_count: number;
  updated_at: string;
}

export interface ParsingProfile {
  id: string;
  name: string;
  sender_domain: string | null;
  header_hash: string;
  raw_headers: string[];
  column_map: Record<string, number>;
  is_active: boolean;
  updated_at: string;
}

export interface RcAliasItem {
  id: string;
  label: string;
  keywords: string;
  canonical_address: string;
  enabled: boolean;
}

export interface UIUser {
  id: string;
  username: string;
  role: "admin" | "users";
  is_active: boolean;
  created_at: string;
}

export interface ApiToken {
  id: string;
  name: string;
  scope: string;
  token_prefix: string;
  is_active: boolean;
  expires_at: string | null;
  last_used_at: string | null;
  created_at: string;
}

export interface ApiTokenCreated extends ApiToken {
  token: string;
}

export interface AllSettings {
  imap: {
    enabled: boolean;
    host: string;
    port: number;
    security_mode: string;
    use_ssl: boolean;
    username: string;
    password?: string | null;
    password_configured?: boolean;
    folder: string;
    mark_seen: boolean;
    poll_interval_sec: number;
    allowed_senders: string[];
  };
  address: {
    dadata_mode: string;
    dadata_daily_limit: number;
    prefer_dadata?: boolean;
    dadata_api_key?: string | null;
    dadata_secret_key?: string | null;
    clear_dadata_keys?: boolean;
    dadata_api_key_configured?: boolean;
    dadata_secret_key_configured?: boolean;
    pg_trgm_threshold: number;
    auto_approve_threshold: number;
    use_local_gar: boolean;
    use_fias_public_api: boolean;
    auto_enrich_city: boolean;
    default_city_hint: string;
    default_region_hint: string;
    require_house_fias_for_auto: boolean;
    auto_send_to_1c: boolean;
  };
  ocr: {
    engine: string;
    dpi: number;
    min_text_chars_per_page: number;
    min_order_date: string;
  };
  retention: {
    enabled: boolean;
    retention_days: number;
    delete_statuses: string[];
  };
  secrets_status: Record<string, boolean>;
}

export interface OrderFilterParams {
  status?: string;
  is_duplicate?: string;
  q?: string;
  order_guid?: string;
  row_guid?: string;
  inn?: string;
  departure_date?: string;
  departure_date_from?: string;
  departure_date_to?: string;
  address?: string;
  origin_address?: string;
  dest_address?: string;
}

export function buildOrderFilterQuery(filters: OrderFilterParams): URLSearchParams {
  const params = new URLSearchParams();
  if (filters.status) params.set("status", filters.status);
  if (filters.is_duplicate) params.set("is_duplicate", filters.is_duplicate);
  if (filters.q?.trim()) params.set("q", filters.q.trim());
  if (filters.order_guid?.trim()) params.set("order_guid", filters.order_guid.trim());
  if (filters.row_guid?.trim()) params.set("row_guid", filters.row_guid.trim());
  if (filters.inn?.trim()) params.set("inn", filters.inn.trim());
  if (filters.departure_date?.trim()) params.set("departure_date", filters.departure_date.trim());
  if (filters.departure_date_from?.trim()) params.set("departure_date_from", filters.departure_date_from.trim());
  if (filters.departure_date_to?.trim()) params.set("departure_date_to", filters.departure_date_to.trim());
  if (filters.address?.trim()) params.set("address", filters.address.trim());
  if (filters.origin_address?.trim()) params.set("origin_address", filters.origin_address.trim());
  if (filters.dest_address?.trim()) params.set("dest_address", filters.dest_address.trim());
  return params;
}

async function request<T>(url: string, init: RequestInit = {}): Promise<T> {
  const headers = new Headers(init.headers);
  if (!(init.body instanceof FormData) && !headers.has("Content-Type")) {
    headers.set("Content-Type", "application/json");
  }
  const resp = await fetch(url, {
    ...init,
    headers,
    credentials: "include",
  });
  if (!resp.ok) {
    let msg = `HTTP ${resp.status}`;
    try {
      const body = await resp.json();
      msg = body.detail || body.message || msg;
    } catch {
      /* ignore */
    }
    throw new Error(msg);
  }
  return (await resp.json()) as T;
}

export const api = {
  me: () => request<{ username: string; role: "admin" | "users" }>("/api/v1/auth/me"),
  login: (username: string, password: string) =>
    request<{ access_token: string; username: string; role: "admin" | "users" }>("/api/v1/auth/login", {
      method: "POST",
      body: JSON.stringify({ username, password }),
    }),
  logout: () => request<{ status: string }>("/api/v1/auth/logout", { method: "POST" }),
  changeOwnCredentials: (payload: {
    current_password: string;
    new_username?: string;
    new_password?: string;
  }) =>
    request<{ access_token: string; username: string; role: "admin" | "users" }>(
      "/api/v1/auth/credentials",
      {
        method: "PUT",
        body: JSON.stringify(payload),
      }
    ),
  listUsers: () => request<UIUser[]>("/api/v1/auth/users"),
  createUser: (payload: { username: string; password: string; role: "admin" | "users" }) =>
    request<UIUser>("/api/v1/auth/users", {
      method: "POST",
      body: JSON.stringify(payload),
    }),
  updateUser: (
    id: string,
    payload: { username?: string; password?: string; role?: "admin" | "users"; is_active?: boolean }
  ) =>
    request<UIUser>(`/api/v1/auth/users/${id}`, {
      method: "PATCH",
      body: JSON.stringify(payload),
    }),
  deleteUser: (id: string) =>
    request<{ status: string }>(`/api/v1/auth/users/${id}`, { method: "DELETE" }),
  health: () => request<HealthData>("/api/v1/health"),

  stats: () =>
    request<{
      orders_by_status: Record<string, number>;
      duplicates_count?: number;
      jobs_by_status: Record<string, number>;
      quarantine: Array<{ id: string; attachment_id: string; attempts: number; last_error: string | null }>;
    }>("/api/v1/orders/stats"),

  listOrders: (
    filters: OrderFilterParams | string = "",
    limit = 20,
    offset = 0
  ) => {
    const f: OrderFilterParams =
      typeof filters === "string" ? { status: filters } : filters;
    const params = buildOrderFilterQuery(f);
    params.set("limit", String(limit));
    params.set("offset", String(offset));
    return request<OrderSummary[]>(`/api/v1/orders?${params.toString()}`);
  },
  getOrder: (id: string) => request<OrderDetail>(`/api/v1/orders/${id}`),
  getOneCPayload: (id: string) => request<Record<string, unknown>>(`/api/v1/orders/${id}/1c-payload`),
  uploadFile: (file: File, processNow = false) => {
    const fd = new FormData();
    fd.append("file", file);
    return request<{ order_id: string | null; status: string; detected_format: string }>(
      `/api/v1/orders/upload?process_now=${processNow ? "true" : "false"}`,
      { method: "POST", body: fd }
    );
  },
  reviewOrder: (id: string, payload: Record<string, unknown>) =>
    request<OrderDetail>(`/api/v1/orders/${id}/review`, {
      method: "PATCH",
      body: JSON.stringify(payload),
    }),
  reparseOrder: (id: string) =>
    request<OrderDetail>(`/api/v1/orders/${id}/reparse`, { method: "POST" }),
  rejectOrder: (id: string) =>
    request<OrderDetail>(`/api/v1/orders/${id}/reject`, { method: "POST" }),
  setOrderDuplicate: (id: string, isDuplicate: boolean) =>
    request<OrderDetail>(
      `/api/v1/orders/${id}/duplicate?is_duplicate=${isDuplicate ? "true" : "false"}`,
      { method: "POST" }
    ),
  retryQuarantine: () =>
    request<{ retried_jobs: number }>("/api/v1/orders/quarantine/retry", { method: "POST" }),

  suggestAddress: (q: string) =>
    request<AddressSuggest[]>(`/api/v1/addresses/suggest?q=${encodeURIComponent(q)}&count=6`),
  testAddress: (raw_address: string) =>
    request<Record<string, unknown>>("/api/v1/addresses/test", {
      method: "POST",
      body: JSON.stringify({ raw_address }),
    }),
  listCache: (q = "") =>
    request<AddressCacheEntry[]>(
      `/api/v1/addresses/cache${q ? `?q=${encodeURIComponent(q)}` : ""}`
    ),
  upsertCache: (payload: Record<string, unknown>) =>
    request<AddressCacheEntry>("/api/v1/addresses/cache", {
      method: "POST",
      body: JSON.stringify(payload),
    }),
  deleteCache: (id: string) =>
    request<{ status: string }>(`/api/v1/addresses/cache/${id}`, { method: "DELETE" }),

  listRcAliases: () =>
    request<{ items: RcAliasItem[] }>("/api/v1/addresses/rc-aliases"),
  saveRcAliases: (items: RcAliasItem[]) =>
    request<{ items: RcAliasItem[] }>("/api/v1/addresses/rc-aliases", {
      method: "PUT",
      body: JSON.stringify({ items }),
    }),
  resetRcAliases: () =>
    request<{ items: RcAliasItem[] }>("/api/v1/addresses/rc-aliases/reset", {
      method: "POST",
    }),

  listProfiles: () => request<ParsingProfile[]>("/api/v1/profiles"),
  createProfile: (payload: Record<string, unknown>) =>
    request<ParsingProfile>("/api/v1/profiles", {
      method: "POST",
      body: JSON.stringify(payload),
    }),
  deleteProfile: (id: string) =>
    request<{ status: string }>(`/api/v1/profiles/${id}`, { method: "DELETE" }),

  getSettings: () => request<AllSettings>("/api/v1/settings"),
  saveImap: (payload: AllSettings["imap"]) =>
    request<AllSettings["imap"]>("/api/v1/settings/imap", {
      method: "PUT",
      body: JSON.stringify(payload),
    }),
  saveAddressSettings: (payload: AllSettings["address"]) =>
    request<AllSettings["address"]>("/api/v1/settings/address", {
      method: "PUT",
      body: JSON.stringify(payload),
    }),
  saveOcrSettings: (payload: AllSettings["ocr"]) =>
    request<AllSettings["ocr"]>("/api/v1/settings/ocr", {
      method: "PUT",
      body: JSON.stringify(payload),
    }),
  saveRetentionSettings: (payload: AllSettings["retention"]) =>
    request<AllSettings["retention"]>("/api/v1/settings/retention", {
      method: "PUT",
      body: JSON.stringify(payload),
    }),
  runRetentionCleanup: () =>
    request<{
      deleted_orders: number;
      deleted_attachments: number;
      deleted_emails: number;
      deleted_files: number;
      retention_days: number;
    }>("/api/v1/settings/retention/cleanup", { method: "POST" }),
  testImap: () =>
    request<{ ok: boolean; messages_in_folder?: number; error?: string }>(
      "/api/v1/settings/imap/test",
      { method: "POST" }
    ),
  testDadata: () =>
    request<{
      ok: boolean;
      suggest_ok?: boolean;
      clean_ok?: boolean;
      secret_key_configured?: boolean;
      sample_suggest?: string | null;
      sample_clean?: string | null;
      error?: string | null;
    }>("/api/v1/settings/dadata/test", { method: "POST" }),
  listTokens: () => request<ApiToken[]>("/api/v1/settings/tokens"),
  createToken: (payload: { name: string; scope: string; expires_days?: number | null }) =>
    request<ApiTokenCreated>("/api/v1/settings/tokens", {
      method: "POST",
      body: JSON.stringify(payload),
    }),
  deleteToken: (id: string) =>
    request<{ status: string }>(`/api/v1/settings/tokens/${id}`, { method: "DELETE" }),
};
