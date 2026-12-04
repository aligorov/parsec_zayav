import React, { useEffect, useState } from "react";
import {
  CheckCircle2,
  Download,
  FileSpreadsheet,
  FileText,
  RefreshCw,
  Search,
  Sparkles,
  X,
  XCircle,
} from "lucide-react";
import { AddressSuggest, OrderDetail, OrderItem, api } from "../api/client";
import { StatusBadge } from "./StatusBadge";

interface Props {
  orderId: string;
  readOnly?: boolean;
  onClose: () => void;
  onSaved: () => void;
}

export const SplitReviewModal: React.FC<Props> = ({ orderId, readOnly = false, onClose, onSaved }) => {
  const [order, setOrder] = useState<OrderDetail | null>(null);
  const [oneCPayload, setOneCPayload] = useState<Record<string, unknown> | null>(null);
  const [leftTab, setLeftTab] = useState<"preview" | "1c">("preview");
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const [orderNumber, setOrderNumber] = useState("");
  const [orderDate, setOrderDate] = useState("");
  const [inn, setInn] = useState("");
  const [buyerName, setBuyerName] = useState("");
  const [comment, setComment] = useState("");

  const [originNormAddr, setOriginNormAddr] = useState("");
  const [originFiasId, setOriginFiasId] = useState("");
  const [originPostalCode, setOriginPostalCode] = useState("");

  const [normAddress, setNormAddress] = useState("");
  const [fiasId, setFiasId] = useState("");
  const [postalCode, setPostalCode] = useState("");
  const [fiasDetails, setFiasDetails] = useState<Record<string, unknown>>({});

  const [rememberCache, setRememberCache] = useState(true);
  const [items, setItems] = useState<OrderItem[]>([]);

  const [suggestTarget, setSuggestTarget] = useState<"origin" | "dest" | number | null>(null);
  const [suggestField, setSuggestField] = useState<"origin" | "dest">("dest");
  const [suggests, setSuggests] = useState<AddressSuggest[]>([]);
  const [suggestLoading, setSuggestLoading] = useState(false);

  const loadOrder = async () => {
    setLoading(true);
    setError(null);
    try {
      const [detail, payload1c] = await Promise.all([
        api.getOrder(orderId),
        api.getOneCPayload(orderId),
      ]);
      setOrder(detail);
      setOneCPayload(payload1c);
      setOrderNumber(detail.order_number || "");
      setOrderDate(detail.order_date || "");
      setInn(detail.counterparty_inn || "");
      setBuyerName(detail.counterparty_name || "");
      setComment(detail.delivery_comment || "");

      setOriginNormAddr(detail.origin_normalized_address || detail.origin_raw_address || "");
      setOriginFiasId(detail.origin_fias_id || "");
      setOriginPostalCode(detail.origin_postal_code || "");

      setNormAddress(detail.normalized_address || detail.raw_address || "");
      setFiasId(detail.fias_id || "");
      setPostalCode(detail.postal_code || "");
      setFiasDetails(detail.fias_details || {});
      setItems(detail.items || []);
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    loadOrder();
  }, [orderId]);

  const handleSuggest = async (query: string, target: "origin" | "dest" | number, field: "origin" | "dest") => {
    if (query.trim().length < 3) {
      setSuggests([]);
      return;
    }
    setSuggestTarget(target);
    setSuggestField(field);
    setSuggestLoading(true);
    try {
      const res = await api.suggestAddress(query);
      setSuggests(res);
    } catch {
      setSuggests([]);
    } finally {
      setSuggestLoading(false);
    }
  };

  const applySuggestion = (s: AddressSuggest) => {
    if (suggestTarget === "origin") {
      setOriginNormAddr(s.value);
      setOriginFiasId(s.fias_id || "");
      setOriginPostalCode(s.postal_code || "");
      // Also update empty/matching origin rows
      setItems((prev) =>
        prev.map((it) => ({
          ...it,
          origin_normalized_address: s.value,
          origin_fias_id: s.fias_id || "",
          origin_postal_code: s.postal_code || "",
          origin_fias_details: s.fias_details || {},
        }))
      );
    } else if (suggestTarget === "dest") {
      setNormAddress(s.value);
      setFiasId(s.fias_id || "");
      setPostalCode(s.postal_code || "");
      setFiasDetails(s.fias_details || {});
      if (items.length === 1) {
        setItems((prev) =>
          prev.map((it) => ({
            ...it,
            normalized_address: s.value,
            fias_id: s.fias_id || "",
            dest_postal_code: s.postal_code || "",
            dest_fias_details: s.fias_details || {},
          }))
        );
      }
    } else if (typeof suggestTarget === "number") {
      setItems((prev) =>
        prev.map((it, i) => {
          if (i !== suggestTarget) return it;
          if (suggestField === "origin") {
            return {
              ...it,
              origin_normalized_address: s.value,
              origin_fias_id: s.fias_id || "",
              origin_postal_code: s.postal_code || "",
              origin_fias_details: s.fias_details || {},
            };
          }
          return {
            ...it,
            normalized_address: s.value,
            fias_id: s.fias_id || "",
            dest_postal_code: s.postal_code || "",
            dest_fias_details: s.fias_details || {},
          };
        })
      );
    }
    setSuggests([]);
    setSuggestTarget(null);
  };

  const handleSave = async (approve: boolean) => {
    if (!order) return;
    setSaving(true);
    setError(null);
    try {
      await api.reviewOrder(order.id, {
        order_number: orderNumber || null,
        order_date: orderDate || null,
        counterparty_inn: inn || null,
        counterparty_name: buyerName || null,
        delivery_comment: comment || null,
        origin_raw_address: order.origin_raw_address,
        origin_normalized_address: originNormAddr || null,
        origin_fias_id: originFiasId || null,
        origin_postal_code: originPostalCode || null,
        raw_address: order.raw_address,
        normalized_address: normAddress,
        fias_id: fiasId || null,
        postal_code: postalCode || null,
        oktmo: (fiasDetails.oktmo as string) || order.oktmo,
        okato: (fiasDetails.okato as string) || order.okato,
        fias_details: fiasDetails,
        approve_for_1c: approve,
        remember_in_cache: rememberCache,
        items: items.map((it) => ({
          id: it.id,
          customer_inn: it.customer_inn,
          row_num_raw: it.row_num_raw,
          document_number: it.document_number,
          transport_type: it.transport_type,
          origin_raw_address: it.origin_raw_address,
          origin_normalized_address: it.origin_normalized_address,
          origin_fias_id: it.origin_fias_id,
          origin_postal_code: it.origin_postal_code,
          origin_fias_details: it.origin_fias_details,
          departure_date: it.departure_date,
          consignee: it.consignee,
          raw_address: it.raw_address,
          normalized_address: it.normalized_address,
          fias_id: it.fias_id,
          dest_postal_code: it.dest_postal_code,
          dest_fias_details: it.dest_fias_details,
          arrival_date: it.arrival_date,
          pallets: it.pallets,
          weight_kg: it.weight_kg,
          volume_m3: it.volume_m3,
          temperature_regime: it.temperature_regime,
          cost: it.cost,
          comment: it.comment,
          article: it.article,
          name: it.name,
          unit: it.unit,
          quantity: it.quantity,
          price: it.price,
          total: it.total,
        })),
      });
      onSaved();
      onClose();
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setSaving(false);
    }
  };

  const updateItemField = (idx: number, field: keyof OrderItem, value: string) => {
    setItems((prev) =>
      prev.map((it, i) => {
        if (i !== idx) return it;
        if (field === "pallets" || field === "weight_kg" || field === "volume_m3" || field === "cost") {
          const num = value === "" ? null : Number(value);
          return { ...it, [field]: Number.isNaN(num) ? it[field] : num };
        }
        return { ...it, [field]: value };
      })
    );
  };

  return (
    <div className="fixed inset-0 z-50 bg-black/80 backdrop-blur-sm flex items-center justify-center p-2 sm:p-3">
      <div className="bg-slate-900 border border-slate-700 rounded-xl w-full max-w-[98vw] h-[94vh] flex flex-col overflow-hidden shadow-2xl">
        {/* Top bar */}
        <div className="px-4 py-3 border-b border-slate-800 flex flex-wrap items-center justify-between gap-3 bg-slate-900/95">
          <div className="flex items-center gap-3 min-w-0">
            <FileSpreadsheet className="w-5 h-5 text-sky-400 shrink-0" />
            <div className="truncate">
              <div className="flex items-center gap-2">
                <span className="font-semibold text-slate-100 truncate">
                  {order ? `Заявка ${order.order_number || order.filename || order.id.slice(0, 8)}` : "Загрузка..."}
                </span>
                {order && <StatusBadge status={order.status} />}
                {order?.is_duplicate && (
                  <span
                    title="Дубль по ИНН + номер документа + дата отправления + грузополучатель (в 1С не передаётся)"
                    className="text-xs px-2.5 py-0.5 rounded-full font-medium border bg-rose-500/15 text-rose-300 border-rose-500/40"
                  >
                    Дубль (не в 1С)
                  </span>
                )}
                {order && (
                  <span className="text-xs px-2 py-0.5 rounded bg-slate-800 text-slate-300 border border-slate-700">
                    seq #{order.sync_seq} · {order.detected_format}
                  </span>
                )}
                {order && (
                  <span
                    className="text-[11px] font-mono px-2 py-0.5 rounded bg-slate-950 text-sky-300 border border-slate-800"
                    title="GUID заявки (order_guid)"
                  >
                    GUID: {order.order_guid}
                  </span>
                )}
              </div>
              {order?.sender_email && (
                <p className="text-xs text-slate-400 truncate">
                  От: {order.sender_email} — {order.subject}
                </p>
              )}
            </div>
          </div>

          <div className="flex flex-wrap items-center gap-2 shrink-0">
            {order && (
              <>
                <a
                  href={`/api/v1/orders/${order.id}/file`}
                  target="_blank"
                  rel="noreferrer"
                  className="px-2.5 py-1.5 text-xs rounded-lg bg-slate-800 hover:bg-slate-700 text-slate-200 border border-slate-700 inline-flex items-center gap-1"
                >
                  <Download className="w-3.5 h-3.5" /> Исходник
                </a>
                <a
                  href={`/api/v1/orders/${order.id}/export.xlsx?include_guids=true`}
                  className="px-2.5 py-1.5 text-xs rounded-lg bg-emerald-600/20 hover:bg-emerald-600/30 text-emerald-300 border border-emerald-500/30 inline-flex items-center gap-1"
                >
                  <FileSpreadsheet className="w-3.5 h-3.5" /> Эталон .XLSX
                </a>
                <a
                  href={`/api/v1/orders/${order.id}/export.csv?include_guids=true`}
                  className="px-2.5 py-1.5 text-xs rounded-lg bg-slate-800 hover:bg-slate-700 text-slate-200 border border-slate-700 inline-flex items-center gap-1"
                >
                  <FileText className="w-3.5 h-3.5" /> Эталон .CSV
                </a>
                <button
                  onClick={async () => {
                    setSaving(true);
                    try {
                      await api.setOrderDuplicate(order.id, !order.is_duplicate);
                      await loadOrder();
                      onSaved();
                    } finally {
                      setSaving(false);
                    }
                  }}
                  disabled={saving}
                  className={`px-2.5 py-1.5 text-xs rounded-lg border inline-flex items-center gap-1 cursor-pointer ${
                    order.is_duplicate
                      ? "bg-amber-600/20 hover:bg-amber-600/30 text-amber-200 border-amber-500/40"
                      : "bg-slate-800 hover:bg-slate-700 text-slate-300 border-slate-700"
                  }`}
                >
                  {order.is_duplicate ? "Снять дубль" : "Отметить дублем"}
                </button>
                {!readOnly && (
                  <button
                    onClick={async () => {
                      setSaving(true);
                      try {
                        await api.reparseOrder(order.id);
                        await loadOrder();
                        onSaved();
                      } finally {
                        setSaving(false);
                      }
                    }}
                    disabled={saving}
                    className="px-2.5 py-1.5 text-xs rounded-lg bg-slate-800 hover:bg-slate-700 text-slate-200 border border-slate-700 inline-flex items-center gap-1 cursor-pointer"
                  >
                    <RefreshCw className="w-3.5 h-3.5" /> Перепарсить
                  </button>
                )}
              </>
            )}
            <button onClick={onClose} className="p-1.5 rounded-lg hover:bg-slate-800 text-slate-400 cursor-pointer">
              <X className="w-5 h-5" />
            </button>
          </div>
        </div>

        {error && (
          <div className="px-5 py-2 bg-rose-500/15 border-b border-rose-500/30 text-rose-300 text-sm">
            {error}
          </div>
        )}

        {loading || !order ? (
          <div className="flex-1 flex items-center justify-center text-slate-400">
            Загрузка данных заявки...
          </div>
        ) : (
          <div className="flex-1 grid grid-cols-1 xl:grid-cols-12 min-h-0">
            {/* LEFT (4/12): Document Preview or 1C JSON */}
            <div className="xl:col-span-4 border-r border-slate-800 flex flex-col min-h-0 bg-slate-950/60">
              <div className="px-3 py-2 border-b border-slate-800 flex items-center gap-2 bg-slate-900/50">
                <button
                  onClick={() => setLeftTab("preview")}
                  className={`px-3 py-1 text-xs rounded-md font-medium cursor-pointer ${
                    leftTab === "preview" ? "bg-sky-600 text-white" : "text-slate-400 hover:text-slate-200"
                  }`}
                >
                  Оригинал ({order.preview_data.sheet_name || order.detected_format})
                </button>
                <button
                  onClick={() => setLeftTab("1c")}
                  className={`px-3 py-1 text-xs rounded-md font-medium cursor-pointer ${
                    leftTab === "1c" ? "bg-sky-600 text-white" : "text-slate-400 hover:text-slate-200"
                  }`}
                >
                  JSON 1С + БСП
                </button>
              </div>

              <div className="flex-1 overflow-auto p-3">
                {leftTab === "1c" ? (
                  <pre className="text-[11px] text-emerald-300 bg-slate-950 p-3 rounded-lg border border-slate-800 overflow-auto">
                    {JSON.stringify(oneCPayload, null, 2)}
                  </pre>
                ) : order.detected_format === "pdf" ? (
                  <div className="flex flex-col gap-3 h-full">
                    <iframe
                      title="PDF Preview"
                      src={`/api/v1/orders/${order.id}/file`}
                      className="w-full h-[50vh] rounded-lg border border-slate-800 bg-white"
                    />
                    {order.preview_data.meta_lines && order.preview_data.meta_lines.length > 0 && (
                      <div className="bg-slate-900 border border-slate-800 rounded-lg p-3 text-xs text-slate-300 font-mono space-y-0.5 max-h-48 overflow-auto">
                        {order.preview_data.meta_lines.map((ln, idx) => (
                          <div key={idx}>{ln}</div>
                        ))}
                      </div>
                    )}
                  </div>
                ) : (
                  <div className="space-y-3">
                    {order.preview_data.meta_lines && order.preview_data.meta_lines.length > 0 && (
                      <div className="bg-slate-900 border border-slate-800 rounded-lg p-2.5 text-xs text-slate-300 space-y-0.5">
                        {order.preview_data.meta_lines.map((ln, i) => (
                          <div key={i}>{ln}</div>
                        ))}
                      </div>
                    )}
                    <div className="overflow-auto border border-slate-800 rounded-lg">
                      <table className="w-full text-[11px] text-left border-collapse">
                        <thead className="bg-slate-900 text-slate-300">
                          <tr>
                            {(order.preview_data.headers || []).map((h, i) => (
                              <th key={i} className="px-2 py-1.5 border-b border-r border-slate-800 whitespace-nowrap">
                                {h}
                              </th>
                            ))}
                          </tr>
                        </thead>
                        <tbody>
                          {(order.preview_data.rows || []).map((row, rIdx) => (
                            <tr key={rIdx} className="border-b border-slate-800/60">
                              {row.map((cell, cIdx) => (
                                <td key={cIdx} className="px-2 py-1 border-r border-slate-800/60 text-slate-300">
                                  {cell}
                                </td>
                              ))}
                            </tr>
                          ))}
                        </tbody>
                      </table>
                    </div>
                  </div>
                )}
              </div>
            </div>

            {/* RIGHT (8/12): Canonical 15-column Workbench */}
            <div className="xl:col-span-8 flex flex-col min-h-0 overflow-auto p-4 space-y-3">
              {order.onec_error && (
                <div className="p-2.5 rounded-lg bg-rose-500/15 border border-rose-500/40 text-xs text-rose-200">
                  <strong>Ошибка 1С:</strong> {order.onec_error}
                </div>
              )}
              {order.parse_warnings.length > 0 && (
                <div className="p-2.5 rounded-lg bg-amber-500/10 border border-amber-500/30 text-xs text-amber-200 space-y-0.5">
                  {order.parse_warnings.map((w, idx) => (
                    <div key={idx}>• {w}</div>
                  ))}
                </div>
              )}

              {/* Header defaults + Dual Address Quick Fix */}
              <div className="grid grid-cols-2 md:grid-cols-5 gap-2">
                <div>
                  <label className="text-[11px] text-slate-400">ИНН заказчика</label>
                  <input
                    value={inn}
                    onChange={(e) => setInn(e.target.value)}
                    className="w-full mt-0.5 px-2 py-1 text-xs font-mono rounded bg-slate-950 border border-slate-700 text-slate-100"
                  />
                </div>
                <div>
                  <label className="text-[11px] text-slate-400">Номер документа</label>
                  <input
                    value={orderNumber}
                    onChange={(e) => setOrderNumber(e.target.value)}
                    className="w-full mt-0.5 px-2 py-1 text-xs rounded bg-slate-950 border border-slate-700 text-slate-100"
                  />
                </div>
                <div>
                  <label className="text-[11px] text-slate-400">Дата отправления</label>
                  <input
                    value={orderDate}
                    onChange={(e) => setOrderDate(e.target.value)}
                    className="w-full mt-0.5 px-2 py-1 text-xs rounded bg-slate-950 border border-slate-700 text-slate-100"
                  />
                </div>
                <div>
                  <label className="text-[11px] text-slate-400">Заказчик / Грузополучатель</label>
                  <input
                    value={buyerName}
                    onChange={(e) => setBuyerName(e.target.value)}
                    className="w-full mt-0.5 px-2 py-1 text-xs rounded bg-slate-950 border border-slate-700 text-slate-100"
                  />
                </div>
                <div>
                  <label className="text-[11px] text-slate-400">Общий комментарий</label>
                  <input
                    value={comment}
                    onChange={(e) => setComment(e.target.value)}
                    className="w-full mt-0.5 px-2 py-1 text-xs rounded bg-slate-950 border border-slate-700 text-slate-100"
                  />
                </div>
              </div>

              {/* Two Addresses Block: Origin & Destination */}
              <div className="grid grid-cols-1 md:grid-cols-2 gap-3 bg-slate-950/80 border border-slate-800 rounded-xl p-3 relative">
                {/* Origin */}
                <div className="space-y-1.5">
                  <div className="flex items-center justify-between text-xs">
                    <span className="font-semibold text-slate-200 flex items-center gap-1">
                      <Sparkles className="w-3.5 h-3.5 text-sky-400" /> Адрес отправления (Погрузка)
                    </span>
                    <span className="text-[11px] text-slate-400">
                      {order.origin_source} · {Math.round((order.origin_confidence || 0) * 100)}%
                    </span>
                  </div>
                  <div className="flex gap-1.5">
                    <input
                      value={originNormAddr}
                      onChange={(e) => setOriginNormAddr(e.target.value)}
                      placeholder="Эталонный адрес отправления..."
                      className="flex-1 px-2 py-1 text-xs rounded bg-slate-900 border border-slate-700 text-slate-100"
                    />
                    <button
                      type="button"
                      onClick={() => handleSuggest(originNormAddr, "origin", "origin")}
                      disabled={suggestLoading}
                      className="px-2.5 py-1 text-xs rounded bg-sky-600/20 text-sky-300 border border-sky-500/30 cursor-pointer"
                    >
                      <Search className="w-3.5 h-3.5" />
                    </button>
                  </div>
                  <div className="grid grid-cols-2 gap-1.5">
                    <input
                      value={originFiasId}
                      onChange={(e) => setOriginFiasId(e.target.value)}
                      placeholder="FIAS GUID отправления"
                      className="px-2 py-1 text-[11px] font-mono rounded bg-slate-900 border border-slate-800 text-slate-300"
                    />
                    <input
                      value={originPostalCode}
                      onChange={(e) => setOriginPostalCode(e.target.value)}
                      placeholder="Индекс"
                      className="px-2 py-1 text-[11px] font-mono rounded bg-slate-900 border border-slate-800 text-slate-300"
                    />
                  </div>
                  {order.origin_issues?.length > 0 && (
                    <div className="flex flex-wrap gap-1 pt-0.5">
                      {order.origin_issues.map((iss, idx) => (
                        <span
                          key={idx}
                          className="text-[10px] px-1.5 py-0.5 rounded bg-amber-500/15 text-amber-300 border border-amber-500/30"
                        >
                          ⚠ {iss}
                        </span>
                      ))}
                    </div>
                  )}
                </div>

                {/* Destination */}
                <div className="space-y-1.5">
                  <div className="flex items-center justify-between text-xs">
                    <span className="font-semibold text-slate-200 flex items-center gap-1">
                      <Sparkles className="w-3.5 h-3.5 text-emerald-400" /> Адрес разгрузки (Доставка)
                    </span>
                    <span className="text-[11px] text-slate-400">
                      {order.address_source} · {Math.round(order.address_confidence * 100)}%
                    </span>
                  </div>
                  <div className="flex gap-1.5">
                    <input
                      value={normAddress}
                      onChange={(e) => setNormAddress(e.target.value)}
                      placeholder="Эталонный адрес разгрузки..."
                      className="flex-1 px-2 py-1 text-xs rounded bg-slate-900 border border-slate-700 text-slate-100"
                    />
                    <button
                      type="button"
                      onClick={() => handleSuggest(normAddress, "dest", "dest")}
                      disabled={suggestLoading}
                      className="px-2.5 py-1 text-xs rounded bg-sky-600/20 text-sky-300 border border-sky-500/30 cursor-pointer"
                    >
                      <Search className="w-3.5 h-3.5" />
                    </button>
                  </div>
                  <div className="grid grid-cols-2 gap-1.5">
                    <input
                      value={fiasId}
                      onChange={(e) => setFiasId(e.target.value)}
                      placeholder="FIAS GUID разгрузки"
                      className="px-2 py-1 text-[11px] font-mono rounded bg-slate-900 border border-slate-800 text-slate-300"
                    />
                    <input
                      value={postalCode}
                      onChange={(e) => setPostalCode(e.target.value)}
                      placeholder="Индекс"
                      className="px-2 py-1 text-[11px] font-mono rounded bg-slate-900 border border-slate-800 text-slate-300"
                    />
                  </div>
                  {order.dest_issues?.length > 0 && (
                    <div className="flex flex-wrap gap-1 pt-0.5">
                      {order.dest_issues.map((iss, idx) => (
                        <span
                          key={idx}
                          className="text-[10px] px-1.5 py-0.5 rounded bg-amber-500/15 text-amber-300 border border-amber-500/30"
                        >
                          ⚠ {iss}
                        </span>
                      ))}
                    </div>
                  )}
                </div>

                {suggests.length > 0 && (
                  <div className="col-span-full bg-slate-900 border border-sky-500/40 rounded-lg shadow-xl max-h-44 overflow-auto">
                    {suggests.map((s, idx) => (
                      <button
                        key={idx}
                        type="button"
                        onClick={() => applySuggestion(s)}
                        className="w-full text-left px-3 py-1.5 text-xs hover:bg-slate-800 border-b border-slate-800/70 last:border-0 cursor-pointer"
                      >
                        <div className="text-slate-100">{s.value}</div>
                        <div className="text-[10px] text-slate-400">
                          {s.source} · ФИАС: {s.fias_id || "—"} · Индекс: {s.postal_code || "—"}
                        </div>
                      </button>
                    ))}
                  </div>
                )}
              </div>

              <label className="inline-flex items-center gap-2 text-xs text-slate-300 cursor-pointer">
                <input
                  type="checkbox"
                  checked={rememberCache}
                  onChange={(e) => setRememberCache(e.target.checked)}
                />
                Запомнить адреса отправления и разгрузки в кэш ГАР/ФИАС
              </label>

              {/* 15-Column Canonical Table */}
              <div className="space-y-1 flex-1 min-h-0 flex flex-col">
                <div className="text-xs font-semibold text-slate-300">
                  Эталонный шаблон — строки заявки ({items.length})
                </div>
                <div className="overflow-auto border border-slate-800 rounded-lg flex-1 min-h-[200px]">
                  <table className="w-full text-[11px] text-left border-collapse">
                    <thead className="bg-slate-950 text-slate-400 sticky top-0 z-10">
                      <tr>
                        <th className="px-2 py-1.5 border-b border-r border-slate-800 whitespace-nowrap">GUID строки</th>
                        <th className="px-2 py-1.5 border-b border-r border-slate-800 whitespace-nowrap">ИНН заказчика</th>
                        <th className="px-2 py-1.5 border-b border-r border-slate-800">№</th>
                        <th className="px-2 py-1.5 border-b border-r border-slate-800 whitespace-nowrap">Документ</th>
                        <th className="px-2 py-1.5 border-b border-r border-slate-800 whitespace-nowrap">Вид перевозки</th>
                        <th className="px-2 py-1.5 border-b border-r border-slate-800 whitespace-nowrap">Адрес отправления</th>
                        <th className="px-2 py-1.5 border-b border-r border-slate-800 whitespace-nowrap">Дата отпр.</th>
                        <th className="px-2 py-1.5 border-b border-r border-slate-800 whitespace-nowrap">Грузополучатель</th>
                        <th className="px-2 py-1.5 border-b border-r border-slate-800 whitespace-nowrap">Адрес разгрузки</th>
                        <th className="px-2 py-1.5 border-b border-r border-slate-800 whitespace-nowrap">Дата приб.</th>
                        <th className="px-2 py-1.5 border-b border-r border-slate-800 whitespace-nowrap">Паллет, шт.</th>
                        <th className="px-2 py-1.5 border-b border-r border-slate-800 whitespace-nowrap">Вес, кг</th>
                        <th className="px-2 py-1.5 border-b border-r border-slate-800 whitespace-nowrap">Объем, м3</th>
                        <th className="px-2 py-1.5 border-b border-r border-slate-800 whitespace-nowrap">Темп. режим</th>
                        <th className="px-2 py-1.5 border-b border-r border-slate-800 whitespace-nowrap">Стоимость</th>
                        <th className="px-2 py-1.5 border-b border-slate-800 whitespace-nowrap">Комментарий</th>
                      </tr>
                    </thead>
                    <tbody>
                      {items.map((it, idx) => (
                        <tr
                          key={it.id || idx}
                          className={`border-b border-slate-800/80 hover:bg-slate-800/30 ${
                            it.is_duplicate ? "bg-rose-950/25" : ""
                          }`}
                        >
                          <td
                            className="p-1 border-r border-slate-800 font-mono text-[10px] text-slate-400 whitespace-nowrap"
                            title={`GUID строки: ${it.row_guid || it.id}`}
                          >
                            <div>{(it.row_guid || it.id || "").slice(0, 8)}</div>
                            {it.is_duplicate && (
                              <span className="text-[9px] px-1 py-0.5 rounded bg-rose-500/20 text-rose-300 border border-rose-500/40">
                                дубль
                              </span>
                            )}
                          </td>
                          <td className="p-1 border-r border-slate-800">
                            <input
                              value={it.customer_inn || ""}
                              onChange={(e) => updateItemField(idx, "customer_inn", e.target.value)}
                              className="w-24 bg-transparent outline-none font-mono text-slate-200"
                            />
                          </td>
                          <td className="p-1 border-r border-slate-800">
                            <input
                              value={it.row_num_raw || String(idx + 1)}
                              onChange={(e) => updateItemField(idx, "row_num_raw", e.target.value)}
                              className="w-8 bg-transparent outline-none text-slate-400"
                            />
                          </td>
                          <td className="p-1 border-r border-slate-800">
                            <input
                              value={it.document_number || ""}
                              onChange={(e) => updateItemField(idx, "document_number", e.target.value)}
                              className="w-24 bg-transparent outline-none text-slate-100"
                            />
                          </td>
                          <td className="p-1 border-r border-slate-800">
                            <input
                              value={it.transport_type || ""}
                              onChange={(e) => updateItemField(idx, "transport_type", e.target.value)}
                              className="w-24 bg-transparent outline-none text-slate-200"
                            />
                          </td>
                          <td className="p-1 border-r border-slate-800">
                            <div className="flex items-center gap-1">
                              <input
                                value={it.origin_normalized_address || it.origin_raw_address || ""}
                                onChange={(e) => updateItemField(idx, "origin_normalized_address", e.target.value)}
                                className="w-48 bg-transparent outline-none text-slate-100"
                              />
                              <button
                                type="button"
                                title="Подобрать ФИАС для адреса отправления"
                                onClick={() =>
                                  handleSuggest(
                                    it.origin_normalized_address || it.origin_raw_address || "",
                                    idx,
                                    "origin"
                                  )
                                }
                                className="text-sky-400 hover:text-sky-300 cursor-pointer"
                              >
                                <Search className="w-3 h-3" />
                              </button>
                            </div>
                          </td>
                          <td className="p-1 border-r border-slate-800">
                            <input
                              value={it.departure_date || ""}
                              onChange={(e) => updateItemField(idx, "departure_date", e.target.value)}
                              className="w-24 bg-transparent outline-none text-slate-200"
                            />
                          </td>
                          <td className="p-1 border-r border-slate-800">
                            <input
                              value={it.consignee || ""}
                              onChange={(e) => updateItemField(idx, "consignee", e.target.value)}
                              className="w-32 bg-transparent outline-none text-slate-200"
                            />
                          </td>
                          <td className="p-1 border-r border-slate-800">
                            <div className="flex items-center gap-1">
                              <input
                                value={it.normalized_address || it.raw_address || ""}
                                onChange={(e) => updateItemField(idx, "normalized_address", e.target.value)}
                                className="w-52 bg-transparent outline-none text-slate-100"
                              />
                              <button
                                type="button"
                                title="Подобрать ФИАС для адреса разгрузки"
                                onClick={() =>
                                  handleSuggest(it.normalized_address || it.raw_address || "", idx, "dest")
                                }
                                className="text-emerald-400 hover:text-emerald-300 cursor-pointer"
                              >
                                <Search className="w-3 h-3" />
                              </button>
                            </div>
                          </td>
                          <td className="p-1 border-r border-slate-800">
                            <input
                              value={it.arrival_date || ""}
                              onChange={(e) => updateItemField(idx, "arrival_date", e.target.value)}
                              className="w-24 bg-transparent outline-none text-slate-200"
                            />
                          </td>
                          <td className="p-1 border-r border-slate-800">
                            <input
                              value={it.pallets ?? ""}
                              onChange={(e) => updateItemField(idx, "pallets", e.target.value)}
                              className="w-14 bg-transparent outline-none text-slate-200"
                            />
                          </td>
                          <td className="p-1 border-r border-slate-800">
                            <input
                              value={it.weight_kg ?? ""}
                              onChange={(e) => updateItemField(idx, "weight_kg", e.target.value)}
                              className="w-16 bg-transparent outline-none text-slate-200"
                            />
                          </td>
                          <td className="p-1 border-r border-slate-800">
                            <input
                              value={it.volume_m3 ?? ""}
                              onChange={(e) => updateItemField(idx, "volume_m3", e.target.value)}
                              className="w-14 bg-transparent outline-none text-slate-200"
                            />
                          </td>
                          <td className="p-1 border-r border-slate-800">
                            <input
                              value={it.temperature_regime || ""}
                              onChange={(e) => updateItemField(idx, "temperature_regime", e.target.value)}
                              className="w-20 bg-transparent outline-none text-slate-200"
                            />
                          </td>
                          <td className="p-1 border-r border-slate-800">
                            <input
                              value={it.cost ?? ""}
                              onChange={(e) => updateItemField(idx, "cost", e.target.value)}
                              className="w-20 bg-transparent outline-none text-slate-200"
                            />
                          </td>
                          <td className="p-1">
                            <input
                              value={it.comment || ""}
                              onChange={(e) => updateItemField(idx, "comment", e.target.value)}
                              className="w-36 bg-transparent outline-none text-slate-300"
                            />
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              </div>

              {/* Footer buttons */}
              {readOnly ? (
                <div className="pt-2 border-t border-slate-800 flex items-center justify-between text-xs text-amber-300">
                  <span>Режим только просмотра (роль users): редактирование и утверждение отключены.</span>
                  <button
                    type="button"
                    onClick={onClose}
                    className="px-3.5 py-1.5 rounded-lg bg-slate-800 hover:bg-slate-700 text-slate-200 border border-slate-700 cursor-pointer"
                  >
                    Закрыть
                  </button>
                </div>
              ) : (
                <div className="pt-2 border-t border-slate-800 flex items-center justify-between gap-2">
                  <button
                    type="button"
                    onClick={async () => {
                      setSaving(true);
                      try {
                        await api.rejectOrder(order.id);
                        onSaved();
                        onClose();
                      } finally {
                        setSaving(false);
                      }
                    }}
                    disabled={saving}
                    className="px-3 py-2 text-xs rounded-lg bg-rose-500/15 hover:bg-rose-500/25 text-rose-300 border border-rose-500/30 inline-flex items-center gap-1.5 cursor-pointer"
                  >
                    <XCircle className="w-4 h-4" /> Отклонить
                  </button>
                  <div className="flex items-center gap-2">
                    <button
                      type="button"
                      onClick={() => handleSave(false)}
                      disabled={saving}
                      className="px-3.5 py-2 text-xs rounded-lg bg-slate-800 hover:bg-slate-700 text-slate-200 border border-slate-700 cursor-pointer"
                    >
                      Сохранить черновик
                    </button>
                    <button
                      type="button"
                      onClick={() => handleSave(true)}
                      disabled={saving}
                      className="px-4 py-2 text-xs font-medium rounded-lg bg-emerald-600 hover:bg-emerald-500 text-white inline-flex items-center gap-1.5 cursor-pointer"
                    >
                      <CheckCircle2 className="w-4 h-4" /> Утвердить для 1С
                    </button>
                  </div>
                </div>
              )}
            </div>
          </div>
        )}
      </div>
    </div>
  );
};
