import React, { useEffect, useState } from "react";
import { Plus, Trash2 } from "lucide-react";
import { ParsingProfile, api } from "../api/client";

export const ProfilesPage: React.FC<{ readOnly?: boolean }> = ({ readOnly = false }) => {
  const [profiles, setProfiles] = useState<ParsingProfile[]>([]);
  const [name, setName] = useState("");
  const [domain, setDomain] = useState("");
  const [headerHash, setHeaderHash] = useState("");
  const [colMapJson, setColMapJson] = useState(
    '{"customer_inn": 0, "document_number": 2, "origin_address": 4, "dest_address": 7, "pallets": 9, "weight_kg": 10, "volume_m3": 11, "cost": 13}'
  );

  const load = async () => setProfiles(await api.listProfiles());

  useEffect(() => {
    load();
  }, []);

  const handleCreate = async (e: React.FormEvent) => {
    e.preventDefault();
    await api.createProfile({
      name,
      sender_domain: domain || null,
      header_hash: headerHash,
      raw_headers: [],
      column_map: JSON.parse(colMapJson),
      is_active: true,
    });
    setName("");
    setHeaderHash("");
    load();
  };

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-xl font-semibold text-slate-100">Профили маппинга таблиц</h1>
        <p className="text-xs text-slate-400">
          Привязка нестандартных шапок Excel/TDSheet по отпечатку заголовка (`header_hash`) и домену отправителя
        </p>
      </div>

      {!readOnly && (
        <form onSubmit={handleCreate} className="bg-slate-900 border border-slate-800 rounded-xl p-4 grid grid-cols-1 md:grid-cols-4 gap-3 items-end">
        <div>
          <label className="text-[11px] text-slate-400">Название шаблона</label>
          <input
            required
            value={name}
            onChange={(e) => setName(e.target.value)}
            placeholder="Например: TDSheet УТ11"
            className="w-full mt-0.5 px-2.5 py-1.5 text-xs rounded-lg bg-slate-950 border border-slate-700 text-slate-100"
          />
        </div>
        <div>
          <label className="text-[11px] text-slate-400">Домен отправителя (опц.)</label>
          <input
            value={domain}
            onChange={(e) => setDomain(e.target.value)}
            placeholder="client.ru"
            className="w-full mt-0.5 px-2.5 py-1.5 text-xs rounded-lg bg-slate-950 border border-slate-700 text-slate-100"
          />
        </div>
        <div>
          <label className="text-[11px] text-slate-400">Header Hash (SHA-256)</label>
          <input
            required
            value={headerHash}
            onChange={(e) => setHeaderHash(e.target.value)}
            className="w-full mt-0.5 px-2.5 py-1.5 text-xs font-mono rounded-lg bg-slate-950 border border-slate-700 text-slate-100"
          />
        </div>
        <div>
          <label className="text-[11px] text-slate-400">column_map (JSON)</label>
          <div className="flex gap-2 mt-0.5">
            <input
              required
              value={colMapJson}
              onChange={(e) => setColMapJson(e.target.value)}
              className="flex-1 px-2.5 py-1.5 text-xs font-mono rounded-lg bg-slate-950 border border-slate-700 text-slate-100"
            />
            <button
              type="submit"
              className="px-3 py-1.5 rounded-lg bg-sky-600 hover:bg-sky-500 text-white text-xs inline-flex items-center gap-1 cursor-pointer"
            >
              <Plus className="w-3.5 h-3.5" /> Сохранить
            </button>
          </div>
        </div>
      </form>
      )}

      <div className="bg-slate-900 border border-slate-800 rounded-xl overflow-hidden">
        <table className="w-full text-xs text-left">
          <thead className="bg-slate-950/70 text-slate-400 border-b border-slate-800">
            <tr>
              <th className="px-3 py-2.5">Название</th>
              <th className="px-3 py-2.5">Домен</th>
              <th className="px-3 py-2.5">Header Hash</th>
              <th className="px-3 py-2.5">Маппинг колонок</th>
              <th className="px-3 py-2.5"></th>
            </tr>
          </thead>
          <tbody className="divide-y divide-slate-800">
            {profiles.length === 0 ? (
              <tr>
                <td colSpan={5} className="px-4 py-6 text-center text-slate-500">
                  Сохранённых профилей пока нет — стандартные эвристики работают автоматически.
                </td>
              </tr>
            ) : (
              profiles.map((p) => (
                <tr key={p.id}>
                  <td className="px-3 py-2.5 font-medium text-slate-100">{p.name}</td>
                  <td className="px-3 py-2.5 text-slate-300">{p.sender_domain || "*"}</td>
                  <td className="px-3 py-2.5 font-mono text-slate-400">{p.header_hash.slice(0, 16)}...</td>
                  <td className="px-3 py-2.5 font-mono text-sky-300">{JSON.stringify(p.column_map)}</td>
                  <td className="px-3 py-2.5 text-right">
                    {!readOnly && (
                      <button
                        onClick={async () => {
                          await api.deleteProfile(p.id);
                          load();
                        }}
                        className="p-1 text-slate-500 hover:text-rose-400 cursor-pointer"
                      >
                        <Trash2 className="w-3.5 h-3.5" />
                      </button>
                    )}
                  </td>
                </tr>
              ))
            )}
          </tbody>
        </table>
      </div>
    </div>
  );
};
