import React, { useEffect, useState } from "react";
import {
  Database,
  FlaskConical,
  Pencil,
  Plus,
  RotateCcw,
  Search,
  Trash2,
  Warehouse,
  X,
} from "lucide-react";
import { AddressCacheEntry, RcAliasItem, api } from "../api/client";

export const AddressesPage: React.FC<{ readOnly?: boolean }> = ({ readOnly = false }) => {
  const [activeTab, setActiveTab] = useState<"cache" | "rc">("cache");
  const [testInput, setTestInput] = useState(
    "125009, г. Москва, ул. Тверская, д. 7, корп. 1, Иванов Петр +7-916-555-12-34 (вход со двора)"
  );
  const [testResult, setTestResult] = useState<Record<string, unknown> | null>(null);
  const [cacheQuery, setCacheQuery] = useState("");
  const [cacheRows, setCacheRows] = useState<AddressCacheEntry[]>([]);

  // RC Aliases state
  const [rcAliases, setRcAliases] = useState<RcAliasItem[]>([]);
  const [rcNotice, setRcNotice] = useState<string | null>(null);
  const [rcSaving, setRcSaving] = useState(false);
  const [editingId, setEditingId] = useState<string | null>(null);
  const [formLabel, setFormLabel] = useState("");
  const [formKeywords, setFormKeywords] = useState("");
  const [formAddress, setFormAddress] = useState("");

  const loadCache = async () => {
    const rows = await api.listCache(cacheQuery);
    setCacheRows(rows);
  };

  const loadRcAliases = async () => {
    const res = await api.listRcAliases();
    setRcAliases(res.items || []);
  };

  useEffect(() => {
    loadCache();
    loadRcAliases();
  }, []);

  const runTest = async (e?: React.FormEvent, overrideText?: string) => {
    if (e) e.preventDefault();
    const query = overrideText !== undefined ? overrideText : testInput;
    if (overrideText !== undefined) {
      setTestInput(overrideText);
    }
    const res = await api.testAddress(query);
    setTestResult(res);
    loadCache();
  };

  const persistRcAliases = async (nextItems: RcAliasItem[], msg: string) => {
    setRcSaving(true);
    setRcNotice(null);
    try {
      const res = await api.saveRcAliases(nextItems);
      setRcAliases(res.items || []);
      setRcNotice(msg);
    } catch (err) {
      setRcNotice(`Ошибка сохранения: ${err instanceof Error ? err.message : String(err)}`);
    } finally {
      setRcSaving(false);
    }
  };

  const resetForm = () => {
    setEditingId(null);
    setFormLabel("");
    setFormKeywords("");
    setFormAddress("");
  };

  const handleSaveAliasForm = async (e: React.FormEvent) => {
    e.preventDefault();
    const label = formLabel.trim();
    const keywords = formKeywords.trim();
    const canonical_address = formAddress.trim();
    if (!label || !keywords || !canonical_address) return;

    if (editingId) {
      const next = rcAliases.map((a) =>
        a.id === editingId ? { ...a, label, keywords, canonical_address } : a
      );
      await persistRcAliases(next, `Алиас «${label}» обновлён`);
    } else {
      const next: RcAliasItem[] = [
        ...rcAliases,
        { id: "", label, keywords, canonical_address, enabled: true },
      ];
      await persistRcAliases(next, `Алиас «${label}» добавлен`);
    }
    resetForm();
  };

  const startEdit = (item: RcAliasItem) => {
    setEditingId(item.id);
    setFormLabel(item.label);
    setFormKeywords(item.keywords);
    setFormAddress(item.canonical_address);
  };

  const toggleAlias = async (item: RcAliasItem) => {
    const next = rcAliases.map((a) =>
      a.id === item.id ? { ...a, enabled: !a.enabled } : a
    );
    await persistRcAliases(
      next,
      `Алиас «${item.label}» ${!item.enabled ? "включён" : "отключён"}`
    );
  };

  const deleteAlias = async (item: RcAliasItem) => {
    const next = rcAliases.filter((a) => a.id !== item.id);
    await persistRcAliases(next, `Алиас «${item.label}» удалён`);
    if (editingId === item.id) resetForm();
  };

  const handleResetDefaults = async () => {
    setRcSaving(true);
    setRcNotice(null);
    try {
      const res = await api.resetRcAliases();
      setRcAliases(res.items || []);
      resetForm();
      setRcNotice("Восстановлен стандартный словарь РЦ");
    } finally {
      setRcSaving(false);
    }
  };

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="text-xl font-semibold text-slate-100">Адресный движок (ФИАС/ГАР), кэш и словарь РЦ</h1>
          <p className="text-xs text-slate-400">
            Предочистка от ПДн (ФИО/телефоны), раскрытие сокращённых названий РЦ, триграммный поиск по улице со строгим равенством дома/корпуса
          </p>
        </div>
        <div className="flex items-center gap-1.5 bg-slate-900 border border-slate-800 p-1 rounded-lg">
          <button
            type="button"
            onClick={() => setActiveTab("cache")}
            className={`px-3 py-1.5 rounded-md text-xs font-medium inline-flex items-center gap-1.5 cursor-pointer transition ${
              activeTab === "cache"
                ? "bg-sky-600/25 text-sky-300 border border-sky-500/40"
                : "text-slate-400 hover:text-slate-200 border border-transparent"
            }`}
          >
            <Database className="w-3.5 h-3.5" /> Кэш ГАР/ФИАС ({cacheRows.length})
          </button>
          <button
            type="button"
            onClick={() => setActiveTab("rc")}
            className={`px-3 py-1.5 rounded-md text-xs font-medium inline-flex items-center gap-1.5 cursor-pointer transition ${
              activeTab === "rc"
                ? "bg-sky-600/25 text-sky-300 border border-sky-500/40"
                : "text-slate-400 hover:text-slate-200 border border-transparent"
            }`}
          >
            <Warehouse className="w-3.5 h-3.5" /> Словарь РЦ ({rcAliases.length})
          </button>
        </div>
      </div>

      {/* Live Tester (admin only, т.к. POST /addresses/test) */}
      {!readOnly && (
        <form onSubmit={(e) => runTest(e)} className="bg-slate-900 border border-slate-800 rounded-xl p-4 space-y-3">
          <div className="text-xs font-semibold text-slate-200 flex items-center gap-1.5">
            <FlaskConical className="w-4 h-4 text-sky-400" /> Песочница адресного конвейера
          </div>
          <div className="flex gap-2">
            <input
              value={testInput}
              onChange={(e) => setTestInput(e.target.value)}
              className="flex-1 px-3 py-2 text-xs rounded-lg bg-slate-950 border border-slate-700 text-slate-100"
            />
            <button
              type="submit"
              className="px-4 py-2 text-xs font-medium rounded-lg bg-sky-600 hover:bg-sky-500 text-white cursor-pointer"
            >
              Проверить
            </button>
          </div>
          {testResult && (
            <pre className="text-xs text-emerald-300 bg-slate-950 p-3 rounded-lg border border-slate-800 overflow-auto max-h-72">
              {JSON.stringify(testResult, null, 2)}
            </pre>
          )}
        </form>
      )}

      {activeTab === "cache" ? (
        /* Cache table */
        <div className="bg-slate-900 border border-slate-800 rounded-xl p-4 space-y-3">
          <div className="flex items-center justify-between gap-3">
            <div className="text-xs font-semibold text-slate-200">Сохранённый кэш адресов ({cacheRows.length})</div>
            <div className="flex gap-1.5">
              <input
                value={cacheQuery}
                onChange={(e) => setCacheQuery(e.target.value)}
                placeholder="Фильтр кэша..."
                className="px-2.5 py-1.5 text-xs rounded-lg bg-slate-950 border border-slate-700 text-slate-100"
              />
              <button
                onClick={loadCache}
                className="px-2.5 py-1.5 rounded-lg bg-slate-800 text-slate-300 border border-slate-700 cursor-pointer"
              >
                <Search className="w-3.5 h-3.5" />
              </button>
            </div>
          </div>

          <div className="overflow-x-auto">
            <table className="w-full text-xs text-left">
              <thead className="text-slate-400 border-b border-slate-800">
                <tr>
                  <th className="py-2 pr-3">Эталон</th>
                  <th className="py-2 pr-3">Дом/Корп/Стр</th>
                  <th className="py-2 pr-3">ФИАС GUID</th>
                  <th className="py-2 pr-3">Источник</th>
                  <th className="py-2 pr-3">Хиты</th>
                  <th className="py-2"></th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-800/70">
                {cacheRows.map((c) => (
                  <tr key={c.id}>
                    <td className="py-2 pr-3">
                      <div className="text-slate-100">{c.normalized_address}</div>
                      <div className="text-[10px] text-slate-500">Ключ: {c.canonical_key}</div>
                    </td>
                    <td className="py-2 pr-3 font-mono text-slate-300">
                      д.{c.house_norm || "-"} {c.corpus_norm ? `к.${c.corpus_norm}` : ""}{" "}
                      {c.building_norm ? `с.${c.building_norm}` : ""}
                    </td>
                    <td className="py-2 pr-3 font-mono text-emerald-400">{c.fias_id || "—"}</td>
                    <td className="py-2 pr-3 text-slate-400">
                      {c.source} ({Math.round(c.confidence * 100)}%)
                    </td>
                    <td className="py-2 pr-3 text-slate-300">{c.hit_count}</td>
                    <td className="py-2 text-right">
                      {!readOnly && (
                        <button
                          onClick={async () => {
                            await api.deleteCache(c.id);
                            loadCache();
                          }}
                          className="p-1 text-slate-500 hover:text-rose-400 cursor-pointer"
                        >
                          <Trash2 className="w-3.5 h-3.5" />
                        </button>
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      ) : (
        /* RC Aliases dictionary editor */
        <div className="space-y-4">
          {rcNotice && (
            <div className="px-4 py-2.5 rounded-lg bg-sky-500/15 border border-sky-500/30 text-sky-200 text-xs">
              {rcNotice}
            </div>
          )}

          {!readOnly && (
            <form
              onSubmit={handleSaveAliasForm}
              className="bg-slate-900 border border-slate-800 rounded-xl p-4 space-y-3"
            >
            <div className="flex items-center justify-between gap-2">
              <div className="text-xs font-semibold text-slate-200 flex items-center gap-1.5">
                <Plus className="w-4 h-4 text-emerald-400" />
                {editingId ? "Редактировать алиас РЦ" : "Добавить новый алиас РЦ / склада"}
              </div>
              {editingId && (
                <button
                  type="button"
                  onClick={resetForm}
                  className="text-xs text-slate-400 hover:text-slate-200 inline-flex items-center gap-1 cursor-pointer"
                >
                  <X className="w-3.5 h-3.5" /> Отмена
                </button>
              )}
            </div>
            <div className="grid grid-cols-1 md:grid-cols-3 gap-2.5">
              <div>
                <label className="block text-[11px] text-slate-400 mb-1">Название РЦ / склада</label>
                <input
                  value={formLabel}
                  onChange={(e) => setFormLabel(e.target.value)}
                  placeholder="Напр.: РЦ Пятёрочка Пушкино"
                  required
                  className="w-full px-2.5 py-1.5 text-xs rounded-lg bg-slate-950 border border-slate-700 text-slate-100"
                />
              </div>
              <div>
                <label className="block text-[11px] text-slate-400 mb-1">
                  Ключевые фразы (через запятую)
                </label>
                <input
                  value={formKeywords}
                  onChange={(e) => setFormKeywords(e.target.value)}
                  placeholder="пятерочка пушкино, рц пушкино, x5 пушкино"
                  required
                  className="w-full px-2.5 py-1.5 text-xs rounded-lg bg-slate-950 border border-slate-700 text-slate-100"
                />
              </div>
              <div>
                <label className="block text-[11px] text-slate-400 mb-1">Полный эталонный адрес</label>
                <input
                  value={formAddress}
                  onChange={(e) => setFormAddress(e.target.value)}
                  placeholder="141200, Московская область, г. Пушкино, ..."
                  required
                  className="w-full px-2.5 py-1.5 text-xs rounded-lg bg-slate-950 border border-slate-700 text-slate-100"
                />
              </div>
            </div>
            <div className="flex items-center justify-between gap-2 pt-1">
              <span className="text-[11px] text-slate-500">
                Срабатывает автоматически, если в заявке указано краткое название РЦ без улицы и номера дома (регистр и буква ё/е не важны).
              </span>
              <button
                type="submit"
                disabled={rcSaving}
                className="px-4 py-1.5 rounded-lg bg-emerald-600 hover:bg-emerald-500 text-white text-xs font-medium cursor-pointer shrink-0 disabled:opacity-50"
              >
                {editingId ? "Сохранить изменения" : "Добавить алиас"}
              </button>
            </div>
          </form>
          )}

          <div className="bg-slate-900 border border-slate-800 rounded-xl p-4 space-y-3">
            <div className="flex items-center justify-between gap-3">
              <div className="text-xs font-semibold text-slate-200">
                Активный словарь алиасов РЦ ({rcAliases.length})
              </div>
              {!readOnly && (
                <button
                  type="button"
                  onClick={handleResetDefaults}
                  disabled={rcSaving}
                  className="px-2.5 py-1.5 rounded-lg bg-slate-800 hover:bg-slate-700 text-slate-300 border border-slate-700 text-xs inline-flex items-center gap-1.5 cursor-pointer"
                >
                  <RotateCcw className="w-3.5 h-3.5" /> Сбросить к стандартным
                </button>
              )}
            </div>

            <div className="overflow-x-auto">
              <table className="w-full text-xs text-left">
                <thead className="text-slate-400 border-b border-slate-800">
                  <tr>
                    <th className="py-2 pr-3">Вкл</th>
                    <th className="py-2 pr-3">Название РЦ</th>
                    <th className="py-2 pr-3">Ключевые фразы</th>
                    <th className="py-2 pr-3">Эталонный адрес</th>
                    <th className="py-2 text-right">Действия</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-800/70">
                  {rcAliases.map((item) => (
                    <tr key={item.id} className={!item.enabled ? "opacity-50" : ""}>
                      <td className="py-2.5 pr-3">
                        <input
                          type="checkbox"
                          checked={item.enabled}
                          disabled={readOnly}
                          onChange={() => toggleAlias(item)}
                          className="cursor-pointer disabled:cursor-not-allowed"
                        />
                      </td>
                      <td className="py-2.5 pr-3 font-medium text-slate-100 whitespace-nowrap">
                        {item.label}
                      </td>
                      <td className="py-2.5 pr-3 font-mono text-[11px] text-sky-300">
                        {item.keywords}
                      </td>
                      <td className="py-2.5 pr-3 text-slate-200">{item.canonical_address}</td>
                      <td className="py-2.5 text-right whitespace-nowrap">
                        {!readOnly && (
                          <div className="inline-flex items-center gap-1">
                            <button
                              type="button"
                              title="Проверить в песочнице"
                              onClick={() => runTest(undefined, item.label)}
                              className="px-2 py-1 rounded bg-slate-800 hover:bg-slate-700 text-sky-300 text-[11px] cursor-pointer"
                            >
                              Тест
                            </button>
                            <button
                              type="button"
                              title="Редактировать"
                              onClick={() => startEdit(item)}
                              className="p-1 text-slate-400 hover:text-amber-300 cursor-pointer"
                            >
                              <Pencil className="w-3.5 h-3.5" />
                            </button>
                            <button
                              type="button"
                              title="Удалить"
                              onClick={() => deleteAlias(item)}
                              className="p-1 text-slate-500 hover:text-rose-400 cursor-pointer"
                            >
                              <Trash2 className="w-3.5 h-3.5" />
                            </button>
                          </div>
                        )}
                      </td>
                    </tr>
                  ))}
                  {rcAliases.length === 0 && (
                    <tr>
                      <td colSpan={5} className="py-6 text-center text-slate-500">
                        Словарь пуст — добавьте алиас выше или нажмите «Сбросить к стандартным»
                      </td>
                    </tr>
                  )}
                </tbody>
              </table>
            </div>
          </div>
        </div>
      )}
    </div>
  );
};
