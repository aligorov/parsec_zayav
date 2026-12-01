import React, { useEffect, useState } from "react";
import { FlaskConical, Search, Trash2 } from "lucide-react";
import { AddressCacheEntry, api } from "../api/client";

export const AddressesPage: React.FC = () => {
  const [testInput, setTestInput] = useState(
    "125009, г. Москва, ул. Тверская, д. 7, корп. 1, Иванов Петр +7-916-555-12-34 (вход со двора)"
  );
  const [testResult, setTestResult] = useState<Record<string, unknown> | null>(null);
  const [cacheQuery, setCacheQuery] = useState("");
  const [cacheRows, setCacheRows] = useState<AddressCacheEntry[]>([]);

  const loadCache = async () => {
    const rows = await api.listCache(cacheQuery);
    setCacheRows(rows);
  };

  useEffect(() => {
    loadCache();
  }, []);

  const runTest = async (e: React.FormEvent) => {
    e.preventDefault();
    const res = await api.testAddress(testInput);
    setTestResult(res);
    loadCache();
  };

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-xl font-semibold text-slate-100">Адресный движок (ФИАС/ГАР) и кэш</h1>
        <p className="text-xs text-slate-400">
          Предочистка от ПДн (ФИО/телефоны) и комментариев, триграммный поиск по улице со строгим равенством дома/корпуса
        </p>
      </div>

      {/* Live Tester */}
      <form onSubmit={runTest} className="bg-slate-900 border border-slate-800 rounded-xl p-4 space-y-3">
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

      {/* Cache table */}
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
                    <button
                      onClick={async () => {
                        await api.deleteCache(c.id);
                        loadCache();
                      }}
                      className="p-1 text-slate-500 hover:text-rose-400 cursor-pointer"
                    >
                      <Trash2 className="w-3.5 h-3.5" />
                    </button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </div>
    </div>
  );
};
