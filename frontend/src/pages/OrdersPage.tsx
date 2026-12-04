import React, { useEffect, useRef, useState } from "react";
import { AlertTriangle, Check, Copy, FileSpreadsheet, Filter, RefreshCw, Search, Upload, X } from "lucide-react";
import { OrderFilterParams, OrderSummary, api, buildOrderFilterQuery } from "../api/client";
import { SplitReviewModal } from "../components/SplitReviewModal";
import { StatusBadge } from "../components/StatusBadge";

const TABS = [
  { id: "", label: "Все" },
  { id: "needs_review", label: "На проверке" },
  { id: "ready_for_1c", label: "Готовы для 1С" },
  { id: "synced_to_1c", label: "Выгружены в 1С" },
  { id: "error_1c", label: "Ошибки 1С" },
  { id: "duplicate", label: "Дубли" },
  { id: "rejected", label: "Отклонены" },
];

export const OrdersPage: React.FC<{ readOnly?: boolean }> = ({ readOnly = false }) => {
  const [statusFilter, setStatusFilter] = useState("");
  const [query, setQuery] = useState("");
  const [innFilter, setInnFilter] = useState("");
  const [dateFrom, setDateFrom] = useState("");
  const [dateTo, setDateTo] = useState("");
  const [addrFilter, setAddrFilter] = useState("");
  const [includeGuidsExport, setIncludeGuidsExport] = useState(false);

  const [orders, setOrders] = useState<OrderSummary[]>([]);
  const [stats, setStats] = useState<{
    orders_by_status: Record<string, number>;
    duplicates_count?: number;
    jobs_by_status: Record<string, number>;
    quarantine: Array<{ id: string; attachment_id: string; attempts: number; last_error: string | null }>;
  } | null>(null);
  const [loading, setLoading] = useState(true);
  const [uploading, setUploading] = useState(false);
  const [selectedOrderId, setSelectedOrderId] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [copiedUrl, setCopiedUrl] = useState(false);
  const [page, setPage] = useState(0);
  const [pageSize, setPageSize] = useState(20);
  const fileRef = useRef<HTMLInputElement | null>(null);

  const UUID_RE = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;

  const currentFilters = (): OrderFilterParams => {
    const trimmedQ = query.trim();
    const isUuid = UUID_RE.test(trimmedQ);
    return {
      status: statusFilter === "duplicate" ? "" : statusFilter,
      is_duplicate: statusFilter === "duplicate" ? "true" : undefined,
      q: isUuid ? "" : query,
      order_guid: isUuid ? trimmedQ : "",
      inn: innFilter,
      departure_date_from: dateFrom,
      departure_date_to: dateTo,
      address: addrFilter,
    };
  };

  const exportUrl = (fmt: "xlsx" | "csv") => {
    const params = buildOrderFilterQuery(currentFilters());
    if (includeGuidsExport) params.set("include_guids", "true");
    const qs = params.toString();
    return `/api/v1/orders/export-canonical.${fmt}${qs ? `?${qs}` : ""}`;
  };

  const load = async (
    overrideFilters?: OrderFilterParams,
    overridePage?: number,
    overridePageSize?: number
  ) => {
    setLoading(true);
    try {
      const f = overrideFilters || currentFilters();
      const targetPage = overridePage !== undefined ? overridePage : page;
      const targetSize = overridePageSize !== undefined ? overridePageSize : pageSize;
      const [list, st] = await Promise.all([
        api.listOrders(f, targetSize, targetPage * targetSize),
        api.stats(),
      ]);
      setOrders(list);
      setStats(st);
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    setPage(0);
    load(undefined, 0);
  }, [statusFilter]);

  const handleUpload = async (e: React.ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0];
    if (!file) return;
    setUploading(true);
    setNotice(null);
    try {
      const res = await api.uploadFile(file, false);
      setNotice(
        `Файл "${file.name}" (${res.detected_format}) поставлен в очередь worker. Обновите список через 1-2 сек.`
      );
      setTimeout(load, 1500);
    } catch (err) {
      setNotice(`Ошибка загрузки: ${(err as Error).message}`);
    } finally {
      setUploading(false);
      if (fileRef.current) fileRef.current.value = "";
    }
  };

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="text-xl font-semibold text-slate-100">Входящие заявки и разбор</h1>
          <p className="text-xs text-slate-400">
            Автоматический приём из IMAP / ручная загрузка (.xls TDSheet, .xlsx, .docx, .pdf + OCR) и выгрузка в 1С по OpenAPI
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <input
            ref={fileRef}
            type="file"
            accept=".xls,.xlsx,.xlsm,.docx,.pdf,.csv,.html,.htm,.xml"
            onChange={handleUpload}
            className="hidden"
          />
          <label className="inline-flex items-center gap-1.5 text-[11px] text-slate-300 bg-slate-900 border border-slate-800 px-2.5 py-1.5 rounded-lg cursor-pointer">
            <input
              type="checkbox"
              checked={includeGuidsExport}
              onChange={(e) => setIncludeGuidsExport(e.target.checked)}
            />
            + GUID в экспорт
          </label>
          <a
            href={exportUrl("xlsx")}
            className="px-3 py-2 rounded-lg bg-emerald-600/20 hover:bg-emerald-600/30 text-emerald-300 border border-emerald-500/30 text-xs inline-flex items-center gap-1.5"
          >
            <FileSpreadsheet className="w-4 h-4" /> Выгрузить эталон .XLSX
          </a>
          {!readOnly && (
            <button
              onClick={() => fileRef.current?.click()}
              disabled={uploading}
              className="px-3.5 py-2 rounded-lg bg-sky-600 hover:bg-sky-500 text-white text-xs font-medium inline-flex items-center gap-1.5 cursor-pointer"
            >
              <Upload className="w-4 h-4" />
              {uploading ? "Загрузка..." : "Загрузить заявку (.xls/.xlsx/.docx/.pdf)"}
            </button>
          )}
          <button
            onClick={() => load()}
            className="px-3 py-2 rounded-lg bg-slate-800 hover:bg-slate-700 text-slate-200 border border-slate-700 text-xs inline-flex items-center gap-1.5 cursor-pointer"
          >
            <RefreshCw className="w-4 h-4" /> Обновить
          </button>
        </div>
      </div>

      {notice && (
        <div className="px-4 py-2.5 rounded-lg bg-sky-500/15 border border-sky-500/30 text-sky-200 text-xs">
          {notice}
        </div>
      )}

      {stats && stats.quarantine.length > 0 && (
        <div className="px-4 py-2.5 rounded-lg bg-rose-500/15 border border-rose-500/30 text-rose-200 text-xs flex flex-wrap items-center justify-between gap-2">
          <div className="flex items-center gap-2 min-w-0">
            <AlertTriangle className="w-4 h-4 shrink-0" />
            <span
              className="truncate"
              title={stats.quarantine[0].last_error || undefined}
            >
              В карантине очереди задач: <strong>{stats.quarantine.length}</strong> файлов не удалось разобрать после {stats.quarantine[0].attempts} попыток (
              {((stats.quarantine[0].last_error || "").split("\n")[0] || "").slice(0, 180)})
            </span>
          </div>
          {!readOnly && (
            <button
              onClick={async () => {
                const res = await api.retryQuarantine();
                setNotice(`Повторно поставлено в очередь: ${res.retried_jobs}`);
                setTimeout(() => load(), 1000);
              }}
              className="px-2.5 py-1 rounded bg-rose-600/30 hover:bg-rose-600/50 border border-rose-500/40 text-rose-100 text-[11px] shrink-0 cursor-pointer"
            >
              Повторить разбор
            </button>
          )}
        </div>
      )}

      {/* Filter tabs + API filters (ИНН, дата отгрузки, адрес) */}
      <div className="space-y-2.5">
        <div className="flex flex-wrap gap-1.5">
          {TABS.map((t) => {
            const count =
              t.id === ""
                ? Object.values(stats?.orders_by_status || {}).reduce((a, b) => a + b, 0)
                : t.id === "duplicate"
                ? stats?.duplicates_count || 0
                : stats?.orders_by_status?.[t.id] || 0;
            return (
              <button
                key={t.id}
                onClick={() => setStatusFilter(t.id)}
                className={`px-3 py-1.5 rounded-lg text-xs font-medium border cursor-pointer transition ${
                  statusFilter === t.id
                    ? "bg-sky-600/20 text-sky-300 border-sky-500/40"
                    : "bg-slate-900 text-slate-400 border-slate-800 hover:text-slate-200"
                }`}
              >
                {t.label} <span className="ml-1 opacity-75">({count})</span>
              </button>
            );
          })}
        </div>

        <form
          onSubmit={(e) => {
            e.preventDefault();
            setPage(0);
            load(undefined, 0);
          }}
          className="bg-slate-900/90 border border-slate-800 rounded-xl p-2.5 flex flex-wrap items-center gap-2"
        >
          <span className="text-[11px] text-slate-400 inline-flex items-center gap-1 px-1">
            <Filter className="w-3.5 h-3.5 text-sky-400" /> Фильтры:
          </span>
          <input
            value={innFilter}
            onChange={(e) => setInnFilter(e.target.value)}
            placeholder="ИНН заказчика..."
            className="w-36 px-2.5 py-1.5 rounded-lg bg-slate-950 border border-slate-700 text-xs font-mono text-slate-100"
          />
          <div className="flex items-center gap-1 text-[11px] text-slate-400">
            <span>Отгрузка с</span>
            <input
              type="date"
              value={dateFrom}
              onChange={(e) => setDateFrom(e.target.value)}
              className="px-2 py-1 rounded-lg bg-slate-950 border border-slate-700 text-xs text-slate-100"
            />
            <span>по</span>
            <input
              type="date"
              value={dateTo}
              onChange={(e) => setDateTo(e.target.value)}
              className="px-2 py-1 rounded-lg bg-slate-950 border border-slate-700 text-xs text-slate-100"
            />
          </div>
          <input
            value={addrFilter}
            onChange={(e) => setAddrFilter(e.target.value)}
            placeholder="Адрес (город, улица, регион)..."
            className="w-52 px-2.5 py-1.5 rounded-lg bg-slate-950 border border-slate-700 text-xs text-slate-100"
          />
          <input
            value={query}
            onChange={(e) => setQuery(e.target.value)}
            placeholder="Поиск (№, GUID заявки, грузополучатель, email)..."
            className="flex-1 min-w-[180px] px-2.5 py-1.5 rounded-lg bg-slate-950 border border-slate-700 text-xs text-slate-100"
          />
          <button
            type="submit"
            className="px-3 py-1.5 rounded-lg bg-sky-600/20 hover:bg-sky-600/30 text-sky-300 border border-sky-500/40 text-xs inline-flex items-center gap-1 cursor-pointer"
          >
            <Search className="w-3.5 h-3.5" /> Найти
          </button>
          {(innFilter || dateFrom || dateTo || addrFilter || query) && (
            <button
              type="button"
              onClick={() => {
                setInnFilter("");
                setDateFrom("");
                setDateTo("");
                setAddrFilter("");
                setQuery("");
                setPage(0);
                load({ status: statusFilter, q: "", inn: "", departure_date_from: "", departure_date_to: "", address: "" }, 0);
              }}
              className="px-2.5 py-1.5 rounded-lg bg-slate-800 hover:bg-slate-700 text-slate-300 border border-slate-700 text-xs inline-flex items-center gap-1 cursor-pointer"
            >
              <X className="w-3.5 h-3.5" /> Сбросить
            </button>
          )}
        </form>

        {/* Quick filter examples & live API query */}
        <div className="flex flex-wrap items-center justify-between gap-2 px-1 text-[11px] text-slate-400">
          <div className="flex flex-wrap items-center gap-1.5">
            <span>Примеры фильтров:</span>
            <button
              type="button"
              onClick={() => {
                const sampleInn = orders.find((o) => o.counterparty_inn)?.counterparty_inn || "7718980630";
                setInnFilter(sampleInn);
                setPage(0);
                load({ ...currentFilters(), inn: sampleInn }, 0);
              }}
              className="px-2 py-0.5 rounded bg-slate-900 hover:bg-slate-800 border border-slate-700 text-sky-300 font-mono cursor-pointer"
            >
              ИНН: {orders.find((o) => o.counterparty_inn)?.counterparty_inn || "7718980630"}
            </button>
            <button
              type="button"
              onClick={() => {
                setDateFrom("2026-12-01");
                setDateTo("2026-12-31");
                setPage(0);
                load({ ...currentFilters(), departure_date_from: "2026-12-01", departure_date_to: "2026-12-31" }, 0);
              }}
              className="px-2 py-0.5 rounded bg-slate-900 hover:bg-slate-800 border border-slate-700 text-sky-300 font-mono cursor-pointer"
            >
              Отгрузка: 01.12–31.12
            </button>
            <button
              type="button"
              onClick={() => {
                const sampleAddr = "Москва";
                setAddrFilter(sampleAddr);
                setPage(0);
                load({ ...currentFilters(), address: sampleAddr }, 0);
              }}
              className="px-2 py-0.5 rounded bg-slate-900 hover:bg-slate-800 border border-slate-700 text-sky-300 font-mono cursor-pointer"
            >
              Адрес: Москва
            </button>
            {orders[0]?.order_guid && (
              <button
                type="button"
                onClick={() => {
                  const guid = orders[0].order_guid;
                  setQuery(guid);
                  setPage(0);
                  load({ ...currentFilters(), q: "", order_guid: guid }, 0);
                }}
                className="px-2 py-0.5 rounded bg-slate-900 hover:bg-slate-800 border border-slate-700 text-emerald-300 font-mono cursor-pointer"
              >
                GUID: {orders[0].order_guid.slice(0, 8)}…
              </button>
            )}
          </div>
          <div className="flex items-center gap-1.5 font-mono text-[10px] text-slate-400 max-w-full overflow-x-auto">
            <span className="truncate max-w-md text-slate-500">
              {`/api/v1/orders?${(() => {
                const p = buildOrderFilterQuery(currentFilters());
                p.set("limit", String(pageSize));
                p.set("offset", String(page * pageSize));
                return p.toString();
              })()}`}
            </span>
            <button
              type="button"
              onClick={() => {
                const p = buildOrderFilterQuery(currentFilters());
                p.set("limit", String(pageSize));
                p.set("offset", String(page * pageSize));
                const fullUrl = `${window.location.origin}/api/v1/orders?${p.toString()}`;
                navigator.clipboard?.writeText(fullUrl);
                setCopiedUrl(true);
                setTimeout(() => setCopiedUrl(false), 1500);
              }}
              className="px-2 py-0.5 rounded bg-slate-900 hover:bg-slate-800 border border-slate-700 text-slate-200 inline-flex items-center gap-1 shrink-0 cursor-pointer"
            >
              {copiedUrl ? <Check className="w-3 h-3 text-emerald-400" /> : <Copy className="w-3 h-3" />}
              {copiedUrl ? "Скопировано" : "Копировать URL"}
            </button>
          </div>
        </div>
      </div>

      {/* Table */}
      <div className="bg-slate-900 border border-slate-800 rounded-xl overflow-hidden">
        <div className="overflow-x-auto">
          <table className="w-full text-xs text-left">
            <thead className="bg-slate-950/70 text-slate-400 border-b border-slate-800">
              <tr>
                <th className="px-3 py-2.5">seq</th>
                <th className="px-3 py-2.5">Статус</th>
                <th className="px-3 py-2.5">Документ / ИНН</th>
                <th className="px-3 py-2.5">Откуда (Отправление)</th>
                <th className="px-3 py-2.5">Куда (Разгрузка / ФИАС)</th>
                <th className="px-3 py-2.5">Точность</th>
                <th className="px-3 py-2.5">Стр.</th>
                <th className="px-3 py-2.5">1С</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-800/80">
              {loading ? (
                <tr>
                  <td colSpan={8} className="px-4 py-8 text-center text-slate-500">
                    Загрузка заявок...
                  </td>
                </tr>
              ) : orders.length === 0 ? (
                <tr>
                  <td colSpan={8} className="px-4 py-8 text-center text-slate-500">
                    Заявок пока нет. Загрузите файл `.xls`, `.xlsx` или `.pdf` кнопкой выше или настройте IMAP.
                  </td>
                </tr>
              ) : (
                orders.map((o) => (
                  <tr
                    key={o.id}
                    onClick={() => setSelectedOrderId(o.id)}
                    className="hover:bg-slate-800/50 cursor-pointer transition"
                  >
                    <td className="px-3 py-2.5 font-mono text-slate-400">
                      <div>#{o.sync_seq}</div>
                      <div className="text-[10px] text-slate-500" title={`GUID заявки: ${o.order_guid}`}>
                        {o.order_guid.slice(0, 8)}…
                      </div>
                    </td>
                    <td className="px-3 py-2.5">
                      <div className="flex flex-wrap items-center gap-1">
                        <StatusBadge status={o.status} />
                        {o.is_duplicate && (
                          <span
                            title="Дубль по ИНН + № документа + дата отправления + грузополучатель (в 1С не передаётся)"
                            className="inline-flex items-center px-2 py-0.5 rounded-full text-[11px] font-medium border bg-rose-500/15 text-rose-300 border-rose-500/40"
                          >
                            Дубль
                          </span>
                        )}
                      </div>
                    </td>
                    <td className="px-3 py-2.5 max-w-60">
                      <div
                        className="font-medium text-slate-100 truncate"
                        title={o.order_number ? `№ ${o.order_number}` : o.subject || "Без номера"}
                      >
                        {o.order_number ? `№ ${o.order_number}` : o.subject || "Без номера"}
                      </div>
                      <div className="text-[11px] font-mono text-slate-400 truncate">
                        {o.counterparty_inn ? `ИНН ${o.counterparty_inn}` : o.sender_email || "Ручная"}
                        {o.order_date ? ` · ${o.order_date}` : ""}
                      </div>
                    </td>
                    <td className="px-3 py-2.5 max-w-52">
                      <div className="text-slate-200 truncate">
                        {o.origin_normalized_address || o.origin_raw_address || "—"}
                      </div>
                      {o.origin_fias_id && (
                        <div className="text-[10px] font-mono text-sky-400/90 truncate">
                          ФИАС: {o.origin_fias_id}
                        </div>
                      )}
                      {o.origin_issues?.length > 0 && (
                        <div className="text-[10px] text-amber-400/90 truncate" title={o.origin_issues.join("; ")}>
                          ⚠ {o.origin_issues[0]}
                        </div>
                      )}
                    </td>
                    <td className="px-3 py-2.5 max-w-xs">
                      <div className="text-slate-100 truncate">
                        {o.normalized_address || o.raw_address || "Адрес не найден"}
                      </div>
                      {o.fias_id && (
                        <div className="text-[10px] font-mono text-emerald-400/90 truncate">
                          ФИАС: {o.fias_id}
                        </div>
                      )}
                      {o.dest_issues?.length > 0 && (
                        <div className="text-[10px] text-amber-400/90 truncate" title={o.dest_issues.join("; ")}>
                          ⚠ {o.dest_issues[0]}
                        </div>
                      )}
                    </td>
                    <td className="px-3 py-2.5">
                      <span
                        className={`font-medium ${
                          o.address_confidence >= 0.85
                            ? "text-emerald-400"
                            : o.address_confidence >= 0.6
                            ? "text-amber-400"
                            : "text-rose-400"
                        }`}
                      >
                        {Math.round(o.address_confidence * 100)}%
                      </span>
                      <div className="text-[10px] text-slate-500">{o.address_source}</div>
                    </td>
                    <td className="px-3 py-2.5 text-slate-300">{o.items_count}</td>
                    <td className="px-3 py-2.5 text-[11px]">
                      {o.is_duplicate ? (
                        <span className="text-rose-300" title="Дубликаты не передаются в 1С">
                          Дубль (не в 1С)
                        </span>
                      ) : o.onec_status === "imported" ? (
                        <span className="text-emerald-400">{o.onec_number || "Принята"}</span>
                      ) : o.onec_error ? (
                        <span className="text-rose-400 truncate max-w-32 block" title={o.onec_error}>
                          Ошибка
                        </span>
                      ) : (
                        <span className="text-slate-500">Ожидает</span>
                      )}
                    </td>
                  </tr>
                ))
              )}
            </tbody>
          </table>
        </div>
        <div className="px-3 py-2 bg-slate-950/60 border-t border-slate-800 flex flex-wrap items-center justify-between gap-2 text-xs text-slate-400">
          <div className="flex items-center gap-2">
            <span>
              Стр. <strong className="text-slate-200">{page + 1}</strong> · показано{" "}
              <strong className="text-slate-200">{orders.length}</strong>
            </span>
            <select
              value={pageSize}
              onChange={(e) => {
                const nextSize = Number(e.target.value);
                setPageSize(nextSize);
                setPage(0);
                load(undefined, 0, nextSize);
              }}
              className="px-2 py-1 rounded bg-slate-900 border border-slate-700 text-slate-200 text-xs"
            >
              <option value={20}>по 20</option>
              <option value={50}>по 50</option>
              <option value={100}>по 100</option>
            </select>
          </div>
          <div className="flex items-center gap-1.5">
            <button
              type="button"
              disabled={page === 0 || loading}
              onClick={() => {
                const prev = Math.max(0, page - 1);
                setPage(prev);
                load(undefined, prev);
              }}
              className="px-2.5 py-1 rounded bg-slate-800 hover:bg-slate-700 disabled:opacity-40 border border-slate-700 text-slate-200 cursor-pointer disabled:cursor-not-allowed"
            >
              ← Назад
            </button>
            <button
              type="button"
              disabled={orders.length < pageSize || loading}
              onClick={() => {
                const next = page + 1;
                setPage(next);
                load(undefined, next);
              }}
              className="px-2.5 py-1 rounded bg-slate-800 hover:bg-slate-700 disabled:opacity-40 border border-slate-700 text-slate-200 cursor-pointer disabled:cursor-not-allowed"
            >
              Вперёд →
            </button>
          </div>
        </div>
      </div>

      {selectedOrderId && (
        <SplitReviewModal
          orderId={selectedOrderId}
          readOnly={readOnly}
          onClose={() => setSelectedOrderId(null)}
          onSaved={() => load()}
        />
      )}
    </div>
  );
};
