import React, { useEffect, useState } from "react";
import {
  Database,
  FileCode2,
  Inbox,
  Layers,
  LogOut,
  MapPin,
  Settings as SettingsIcon,
} from "lucide-react";
import { HealthData, api } from "./api/client";
import { AddressesPage } from "./pages/AddressesPage";
import { OneCPage } from "./pages/OneCPage";
import { OrdersPage } from "./pages/OrdersPage";
import { ProfilesPage } from "./pages/ProfilesPage";
import { SettingsPage } from "./pages/SettingsPage";

type NavKey = "orders" | "addresses" | "profiles" | "settings" | "1c";

export const App: React.FC = () => {
  const [user, setUser] = useState<string | null>(null);
  const [role, setRole] = useState<"admin" | "users">("admin");
  const [checkingAuth, setCheckingAuth] = useState(true);
  const [username, setUsername] = useState("admin");
  const [password, setPassword] = useState("");
  const [authError, setAuthError] = useState<string | null>(null);
  const [nav, setNav] = useState<NavKey>("orders");
  const [health, setHealth] = useState<HealthData | null>(null);

  const checkSession = async () => {
    try {
      const res = await api.me();
      setUser(res.username);
      setRole(res.role === "users" ? "users" : "admin");
    } catch {
      setUser(null);
    } finally {
      setCheckingAuth(false);
    }
  };

  useEffect(() => {
    checkSession();
  }, []);

  useEffect(() => {
    const loadHealth = () => api.health().then(setHealth).catch(() => {});
    loadHealth();
    const timer = setInterval(loadHealth, 15000);
    return () => clearInterval(timer);
  }, []);

  const handleLogin = async (e: React.FormEvent) => {
    e.preventDefault();
    setAuthError(null);
    try {
      const res = await api.login(username, password);
      setUser(res.username);
      const nextRole = res.role === "users" ? "users" : "admin";
      setRole(nextRole);
      if (nextRole === "users" && nav === "settings") {
        setNav("orders");
      }
    } catch (err) {
      setAuthError((err as Error).message);
    }
  };

  if (checkingAuth) {
    return (
      <div className="min-h-screen flex items-center justify-center bg-slate-950 text-slate-400 text-sm">
        Проверка сессии...
      </div>
    );
  }

  if (!user) {
    return (
      <div className="min-h-screen flex items-center justify-center bg-slate-950 p-4">
        <form
          onSubmit={handleLogin}
          className="w-full max-w-sm bg-slate-900 border border-slate-800 rounded-2xl p-6 space-y-4 shadow-2xl"
        >
          <div>
            <h1 className="text-lg font-semibold text-slate-100">ГК Заявка — Вход оператора</h1>
            <p className="text-xs text-slate-400 mt-0.5">
              Пароль задаётся в <code>/run/secrets/ui_admin_password</code> (без .env)
            </p>
          </div>
          {authError && (
            <div className="text-xs p-2.5 rounded-lg bg-rose-500/15 border border-rose-500/30 text-rose-300">
              {authError}
            </div>
          )}
          <div>
            <label className="text-xs text-slate-400">Логин</label>
            <input
              value={username}
              onChange={(e) => setUsername(e.target.value)}
              className="w-full mt-1 px-3 py-2 text-sm rounded-lg bg-slate-950 border border-slate-700 text-slate-100"
            />
          </div>
          <div>
            <label className="text-xs text-slate-400">Пароль</label>
            <input
              type="password"
              value={password}
              onChange={(e) => setPassword(e.target.value)}
              className="w-full mt-1 px-3 py-2 text-sm rounded-lg bg-slate-950 border border-slate-700 text-slate-100"
            />
          </div>
          <button
            type="submit"
            className="w-full py-2.5 rounded-lg bg-sky-600 hover:bg-sky-500 text-white text-sm font-medium cursor-pointer"
          >
            Войти
          </button>
        </form>
      </div>
    );
  }

  const isReadOnly = role !== "admin";
  const allNavItems: Array<{ key: NavKey; label: string; icon: React.ReactNode; adminOnly?: boolean }> = [
    { key: "orders", label: "Заявки", icon: <Inbox className="w-4 h-4" /> },
    { key: "addresses", label: "Кэш ГАР/ФИАС", icon: <MapPin className="w-4 h-4" /> },
    { key: "profiles", label: "Профили таблиц", icon: <Layers className="w-4 h-4" /> },
    { key: "settings", label: "Настройки", icon: <SettingsIcon className="w-4 h-4" />, adminOnly: true },
    { key: "1c", label: "1С OpenAPI", icon: <FileCode2 className="w-4 h-4" /> },
  ];
  const navItems = allNavItems.filter((it) => !it.adminOnly || !isReadOnly);

  return (
    <div className="min-h-screen flex flex-col md:flex-row bg-slate-950 text-slate-100">
      <aside className="w-full md:w-64 bg-slate-900 border-b md:border-b-0 md:border-r border-slate-800 p-4 flex flex-col justify-between shrink-0">
        <div className="space-y-6">
          <div>
            <div className="text-base font-bold text-slate-100 tracking-tight">ГК Заявка</div>
            <div className="text-[11px] text-slate-400">Парсер почты · ГАР/ФИАС · 1С</div>
          </div>

          <nav className="space-y-1">
            {navItems.map((it) => (
              <button
                key={it.key}
                onClick={() => setNav(it.key)}
                className={`w-full px-3 py-2 rounded-lg text-xs font-medium flex items-center gap-2.5 cursor-pointer transition ${
                  nav === it.key
                    ? "bg-sky-600/20 text-sky-300 border border-sky-500/30"
                    : "text-slate-400 hover:bg-slate-800 hover:text-slate-200 border border-transparent"
                }`}
              >
                {it.icon}
                {it.label}
              </button>
            ))}
          </nav>
        </div>

        <div className="pt-4 border-t border-slate-800 space-y-2.5 text-[11px]">
          {health && (
            <div className="space-y-1.5 text-slate-400">
              <div className="flex items-center justify-between">
                <span className="inline-flex items-center gap-1">
                  <Database className="w-3.5 h-3.5" /> PostgreSQL
                </span>
                <span className={health.database === "ok" ? "text-emerald-400" : "text-rose-400"}>
                  {health.database}
                </span>
              </div>
              {health.workers.map((w) => (
                <div key={w.worker_name} className="flex items-center justify-between">
                  <span className="truncate">{w.worker_name}</span>
                  <span className="text-sky-300">{w.status}</span>
                </div>
              ))}
              <div className="flex items-center justify-between">
                <span>DaData сегодня</span>
                <span className="font-mono text-slate-200">{health.dadata_usage.total}</span>
              </div>
            </div>
          )}

          <div className="flex items-center justify-between pt-2 border-t border-slate-800/80 gap-2">
            <div className="min-w-0">
              <div className="text-slate-300 truncate">{user}</div>
              <div className={`text-[10px] ${isReadOnly ? "text-amber-300" : "text-emerald-400"}`}>
                {isReadOnly ? "Только просмотр (users)" : "Администратор"}
              </div>
            </div>
            <button
              onClick={async () => {
                await api.logout();
                setUser(null);
              }}
              className="text-slate-400 hover:text-rose-300 inline-flex items-center gap-1 cursor-pointer shrink-0"
            >
              <LogOut className="w-3.5 h-3.5" /> Выход
            </button>
          </div>
        </div>
      </aside>

      <main className="flex-1 min-w-0 p-5 md:p-6 overflow-auto">
        {nav === "orders" && <OrdersPage readOnly={isReadOnly} />}
        {nav === "addresses" && <AddressesPage readOnly={isReadOnly} />}
        {nav === "profiles" && <ProfilesPage readOnly={isReadOnly} />}
        {nav === "settings" && !isReadOnly && (
          <SettingsPage currentUsername={user} onUsernameChanged={(u) => setUser(u)} />
        )}
        {nav === "1c" && <OneCPage />}
      </main>
    </div>
  );
};

export default App;
