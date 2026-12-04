import React, { useEffect, useState } from "react";
import { CheckCircle2, Clock, Copy, KeyRound, Mail, Pencil, Plus, Save, ShieldAlert, Trash2, Users, X } from "lucide-react";
import { AllSettings, ApiToken, UIUser, api } from "../api/client";

interface SettingsPageProps {
  currentUsername?: string;
  onUsernameChanged?: (newUsername: string) => void;
}

export const SettingsPage: React.FC<SettingsPageProps> = ({ currentUsername = "admin", onUsernameChanged }) => {
  const [settings, setSettings] = useState<AllSettings | null>(null);
  const [tokens, setTokens] = useState<ApiToken[]>([]);
  const [users, setUsers] = useState<UIUser[]>([]);
  const [credCurrentPass, setCredCurrentPass] = useState("");
  const [credNewUsername, setCredNewUsername] = useState(currentUsername);
  const [credNewPass, setCredNewPass] = useState("");
  const [authNotice, setAuthNotice] = useState<{ ok: boolean; text: string } | null>(null);
  const [newUserLogin, setNewUserLogin] = useState("");
  const [newUserPass, setNewUserPass] = useState("");
  const [newUserRole, setNewUserRole] = useState<"users" | "admin">("users");
  const [editingUserId, setEditingUserId] = useState<string | null>(null);
  const [editUserLogin, setEditUserLogin] = useState("");
  const [editUserPass, setEditUserPass] = useState("");
  const [editUserRole, setEditUserRole] = useState<"users" | "admin">("users");
  const [tokenName, setTokenName] = useState("1С Основная");
  const [tokenScope, setTokenScope] = useState("all");
  const [tokenExpiresDays, setTokenExpiresDays] = useState<string>("");
  const [createdTokenValue, setCreatedTokenValue] = useState<string | null>(null);
  const [copiedToken, setCopiedToken] = useState(false);

  const [imapPassword, setImapPassword] = useState("");
  const [allowedSendersText, setAllowedSendersText] = useState("");
  const [imapTest, setImapTest] = useState<{ ok: boolean; messages_in_folder?: number; error?: string } | null>(null);
  const [dadataApiKey, setDadataApiKey] = useState("");
  const [dadataSecretKey, setDadataSecretKey] = useState("");
  const [dadataTest, setDadataTest] = useState<{
    ok: boolean;
    suggest_ok?: boolean;
    clean_ok?: boolean;
    secret_key_configured?: boolean;
    sample_suggest?: string | null;
    sample_clean?: string | null;
    error?: string | null;
  } | null>(null);
  const [cleanupMsg, setCleanupMsg] = useState<string | null>(null);
  const [savedMsg, setSavedMsg] = useState<string | null>(null);

  const loadUsers = async () => {
    try {
      const list = await api.listUsers();
      setUsers(list);
    } catch {
      /* ignore */
    }
  };

  useEffect(() => {
    Promise.all([api.getSettings(), api.listTokens(), api.listUsers()]).then(([s, tks, usrs]) => {
      setSettings(s);
      setAllowedSendersText((s.imap.allowed_senders || []).join(", "));
      setTokens(tks);
      setUsers(usrs);
    });
  }, []);

  useEffect(() => {
    setCredNewUsername(currentUsername);
  }, [currentUsername]);

  if (!settings) {
    return <div className="text-sm text-slate-400">Загрузка настроек...</div>;
  }

  const notifySaved = (label: string) => {
    setSavedMsg(`${label} сохранены в PostgreSQL и отправлен NOTIFY воркерам.`);
    setTimeout(() => setSavedMsg(null), 4000);
  };

  return (
    <div className="space-y-6 max-w-4xl">
      <div>
        <h1 className="text-xl font-semibold text-slate-100">Настройки системы (PostgreSQL + Docker Secrets)</h1>
        <p className="text-xs text-slate-400">
          Изменение настроек применяется мгновенно через PostgreSQL LISTEN/NOTIFY без перезапуска контейнеров.
        </p>
      </div>

      {savedMsg && (
        <div className="px-4 py-2 rounded-lg bg-emerald-500/15 border border-emerald-500/30 text-emerald-300 text-xs">
          {savedMsg}
        </div>
      )}

      {/* Users & Credentials management */}
      <div className="bg-slate-900 border border-slate-800 rounded-xl p-4 space-y-4">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div>
            <div className="text-xs font-semibold text-slate-200 flex items-center gap-1.5">
              <Users className="w-4 h-4 text-sky-400" /> Учётные записи Web UI, смена логина/пароля и права доступа
            </div>
            <div className="text-[11px] text-slate-400 mt-0.5">
              Роль <span className="font-mono text-amber-300">users</span> даёт доступ <strong>только на просмотр</strong> и экспорт (без редактирования, загрузки и настроек).
            </div>
          </div>
        </div>

        {authNotice && (
          <div
            className={`px-3 py-2 rounded-lg text-xs border ${
              authNotice.ok
                ? "bg-emerald-500/15 border-emerald-500/30 text-emerald-300"
                : "bg-rose-500/15 border-rose-500/30 text-rose-300"
            }`}
          >
            {authNotice.text}
          </div>
        )}

        {/* Change own credentials */}
        <form
          onSubmit={async (e) => {
            e.preventDefault();
            setAuthNotice(null);
            try {
              const res = await api.changeOwnCredentials({
                current_password: credCurrentPass,
                new_username: credNewUsername.trim(),
                new_password: credNewPass,
              });
              setCredCurrentPass("");
              setCredNewPass("");
              if (onUsernameChanged && res.username) {
                onUsernameChanged(res.username);
              }
              await loadUsers();
              setAuthNotice({ ok: true, text: `Логин/пароль для «${res.username}» обновлены, сессия продлена.` });
            } catch (err) {
              setAuthNotice({ ok: false, text: (err as Error).message });
            }
          }}
          className="bg-slate-950/60 border border-slate-800 rounded-lg p-3 space-y-2.5"
        >
          <div className="text-[11px] font-medium text-slate-300">
            Смена логина и/или пароля текущего администратора (<span className="font-mono text-sky-300">{currentUsername}</span>)
          </div>
          <div className="grid grid-cols-1 md:grid-cols-4 gap-2 items-end">
            <div>
              <label className="text-[11px] text-slate-400">Текущий пароль *</label>
              <input
                type="password"
                required
                value={credCurrentPass}
                onChange={(e) => setCredCurrentPass(e.target.value)}
                placeholder="••••••••"
                className="w-full mt-0.5 px-2.5 py-1.5 text-xs rounded-lg bg-slate-900 border border-slate-700 text-slate-100"
              />
            </div>
            <div>
              <label className="text-[11px] text-slate-400">Новый логин</label>
              <input
                value={credNewUsername}
                onChange={(e) => setCredNewUsername(e.target.value)}
                placeholder="admin"
                className="w-full mt-0.5 px-2.5 py-1.5 text-xs rounded-lg bg-slate-900 border border-slate-700 text-slate-100"
              />
            </div>
            <div>
              <label className="text-[11px] text-slate-400">Новый пароль (опц.)</label>
              <input
                type="password"
                value={credNewPass}
                onChange={(e) => setCredNewPass(e.target.value)}
                placeholder="Оставьте пустым, если не меняете"
                className="w-full mt-0.5 px-2.5 py-1.5 text-xs rounded-lg bg-slate-900 border border-slate-700 text-slate-100"
              />
            </div>
            <button
              type="submit"
              className="px-3 py-1.5 rounded-lg bg-sky-600 hover:bg-sky-500 text-white text-xs font-medium inline-flex items-center justify-center gap-1.5 cursor-pointer"
            >
              <Save className="w-3.5 h-3.5" /> Сменить логин/пароль
            </button>
          </div>
        </form>

        {/* Create new user */}
        <form
          onSubmit={async (e) => {
            e.preventDefault();
            setAuthNotice(null);
            try {
              const created = await api.createUser({
                username: newUserLogin.trim(),
                password: newUserPass,
                role: newUserRole,
              });
              setNewUserLogin("");
              setNewUserPass("");
              setNewUserRole("users");
              await loadUsers();
              setAuthNotice({ ok: true, text: `Пользователь «${created.username}» (${created.role}) создан.` });
            } catch (err) {
              setAuthNotice({ ok: false, text: (err as Error).message });
            }
          }}
          className="grid grid-cols-1 md:grid-cols-4 gap-2 items-end"
        >
          <div>
            <label className="text-[11px] text-slate-400">Новый пользователь (логин)</label>
            <input
              required
              value={newUserLogin}
              onChange={(e) => setNewUserLogin(e.target.value)}
              placeholder="viewer1"
              className="w-full mt-0.5 px-2.5 py-1.5 text-xs rounded-lg bg-slate-950 border border-slate-700 text-slate-100"
            />
          </div>
          <div>
            <label className="text-[11px] text-slate-400">Пароль (от 4 симв.)</label>
            <input
              type="password"
              required
              minLength={4}
              value={newUserPass}
              onChange={(e) => setNewUserPass(e.target.value)}
              placeholder="••••••••"
              className="w-full mt-0.5 px-2.5 py-1.5 text-xs rounded-lg bg-slate-950 border border-slate-700 text-slate-100"
            />
          </div>
          <div>
            <label className="text-[11px] text-slate-400">Роль</label>
            <select
              value={newUserRole}
              onChange={(e) => setNewUserRole(e.target.value as "users" | "admin")}
              className="w-full mt-0.5 px-2.5 py-1.5 text-xs rounded-lg bg-slate-950 border border-slate-700 text-slate-100"
            >
              <option value="users">users — только просмотр</option>
              <option value="admin">admin — полный доступ</option>
            </select>
          </div>
          <button
            type="submit"
            className="px-3 py-1.5 rounded-lg bg-emerald-600 hover:bg-emerald-500 text-white text-xs font-medium inline-flex items-center justify-center gap-1.5 cursor-pointer"
          >
            <Plus className="w-3.5 h-3.5" /> Добавить пользователя
          </button>
        </form>

        {/* Users table */}
        <div className="overflow-x-auto">
          <table className="w-full text-xs text-left">
            <thead className="text-slate-400 border-b border-slate-800">
              <tr>
                <th className="py-2 pr-3">Логин</th>
                <th className="py-2 pr-3">Роль</th>
                <th className="py-2 pr-3">Статус</th>
                <th className="py-2 text-right">Действия</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-800/70">
              {users.map((u) => {
                const isEditing = editingUserId === u.id;
                return (
                  <tr key={u.id}>
                    <td className="py-2 pr-3">
                      {isEditing ? (
                        <div className="flex flex-wrap gap-1.5">
                          <input
                            value={editUserLogin}
                            onChange={(e) => setEditUserLogin(e.target.value)}
                            className="px-2 py-1 text-xs rounded bg-slate-950 border border-slate-700 text-slate-100 w-32"
                          />
                          <input
                            type="password"
                            value={editUserPass}
                            onChange={(e) => setEditUserPass(e.target.value)}
                            placeholder="Новый пароль (опц.)"
                            className="px-2 py-1 text-xs rounded bg-slate-950 border border-slate-700 text-slate-100 w-40"
                          />
                        </div>
                      ) : (
                        <span className="font-mono text-slate-100">{u.username}</span>
                      )}
                    </td>
                    <td className="py-2 pr-3">
                      {isEditing ? (
                        <select
                          value={editUserRole}
                          onChange={(e) => setEditUserRole(e.target.value as "users" | "admin")}
                          className="px-2 py-1 text-xs rounded bg-slate-950 border border-slate-700 text-slate-100"
                        >
                          <option value="users">users (только просмотр)</option>
                          <option value="admin">admin (полный доступ)</option>
                        </select>
                      ) : (
                        <span
                          className={`px-2 py-0.5 rounded text-[11px] font-mono border ${
                            u.role === "admin"
                              ? "bg-emerald-500/15 text-emerald-300 border-emerald-500/30"
                              : "bg-amber-500/15 text-amber-300 border-amber-500/30"
                          }`}
                        >
                          {u.role === "admin" ? "admin" : "users (только просмотр)"}
                        </span>
                      )}
                    </td>
                    <td className="py-2 pr-3">
                      <button
                        type="button"
                        onClick={async () => {
                          setAuthNotice(null);
                          try {
                            await api.updateUser(u.id, { is_active: !u.is_active });
                            await loadUsers();
                          } catch (err) {
                            setAuthNotice({ ok: false, text: (err as Error).message });
                          }
                        }}
                        className={`text-[11px] cursor-pointer ${
                          u.is_active ? "text-emerald-400" : "text-slate-500 line-through"
                        }`}
                      >
                        {u.is_active ? "Активен" : "Отключён"}
                      </button>
                    </td>
                    <td className="py-2 text-right whitespace-nowrap">
                      {isEditing ? (
                        <div className="inline-flex items-center gap-1">
                          <button
                            type="button"
                            onClick={async () => {
                              setAuthNotice(null);
                              try {
                                const updated = await api.updateUser(u.id, {
                                  username: editUserLogin.trim(),
                                  password: editUserPass || undefined,
                                  role: editUserRole,
                                });
                                setEditingUserId(null);
                                if (u.username === currentUsername && onUsernameChanged) {
                                  onUsernameChanged(updated.username);
                                }
                                await loadUsers();
                                setAuthNotice({ ok: true, text: `Пользователь «${updated.username}» обновлён.` });
                              } catch (err) {
                                setAuthNotice({ ok: false, text: (err as Error).message });
                              }
                            }}
                            className="px-2 py-1 rounded bg-emerald-600 hover:bg-emerald-500 text-white text-[11px] cursor-pointer"
                          >
                            Сохранить
                          </button>
                          <button
                            type="button"
                            onClick={() => setEditingUserId(null)}
                            className="p-1 text-slate-400 hover:text-slate-200 cursor-pointer"
                          >
                            <X className="w-3.5 h-3.5" />
                          </button>
                        </div>
                      ) : (
                        <div className="inline-flex items-center gap-1">
                          <button
                            type="button"
                            title="Изменить логин / пароль / роль"
                            onClick={() => {
                              setEditingUserId(u.id);
                              setEditUserLogin(u.username);
                              setEditUserPass("");
                              setEditUserRole(u.role);
                            }}
                            className="p-1 text-slate-400 hover:text-amber-300 cursor-pointer"
                          >
                            <Pencil className="w-3.5 h-3.5" />
                          </button>
                          <button
                            type="button"
                            title="Удалить пользователя"
                            onClick={async () => {
                              setAuthNotice(null);
                              try {
                                await api.deleteUser(u.id);
                                await loadUsers();
                                setAuthNotice({ ok: true, text: `Пользователь «${u.username}» удалён.` });
                              } catch (err) {
                                setAuthNotice({ ok: false, text: (err as Error).message });
                              }
                            }}
                            className="p-1 text-slate-500 hover:text-rose-400 cursor-pointer"
                          >
                            <Trash2 className="w-3.5 h-3.5" />
                          </button>
                        </div>
                      )}
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      </div>

      {/* Docker Secrets status */}
      <div className="bg-slate-900 border border-slate-800 rounded-xl p-4 space-y-2">
        <div className="text-xs font-semibold text-slate-200 flex items-center gap-1.5">
          <KeyRound className="w-4 h-4 text-sky-400" /> Статус секретов (/run/secrets/*, без .env)
        </div>
        <div className="flex flex-wrap gap-2">
          {Object.entries(settings.secrets_status).map(([k, ok]) => (
            <span
              key={k}
              className={`px-2.5 py-1 rounded-md text-xs font-mono border inline-flex items-center gap-1 ${
                ok
                  ? "bg-emerald-500/10 text-emerald-300 border-emerald-500/30"
                  : "bg-amber-500/10 text-amber-300 border-amber-500/30"
              }`}
            >
              {ok ? <CheckCircle2 className="w-3 h-3" /> : <ShieldAlert className="w-3 h-3" />}
              {k}: {ok ? "задан" : "пусто"}
            </span>
          ))}
        </div>
      </div>

      {/* Bearer / API Tokens */}
      <div className="bg-slate-900 border border-slate-800 rounded-xl p-4 space-y-3">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div>
            <div className="text-xs font-semibold text-slate-200 flex items-center gap-1.5">
              <KeyRound className="w-4 h-4 text-emerald-400" /> Bearer / API-токены (для 1С, Swagger и интеграций)
            </div>
            <p className="text-[11px] text-slate-400 mt-0.5">
              Токен с правом «Полный доступ» подходит и для <code>Authorization: Bearer ...</code> в <code>/docs</code>, и для 1С (<code>X-API-Key</code> или <code>Bearer</code>).
            </p>
          </div>
        </div>

        <div className="grid grid-cols-1 sm:grid-cols-4 gap-2 items-end">
          <div>
            <label className="text-[11px] text-slate-400">Название токена</label>
            <input
              value={tokenName}
              onChange={(e) => setTokenName(e.target.value)}
              placeholder="Напр.: 1С Бухгалтерия"
              className="w-full mt-0.5 px-2.5 py-1.5 text-xs rounded-lg bg-slate-950 border border-slate-700 text-slate-100"
            />
          </div>
          <div>
            <label className="text-[11px] text-slate-400">Область доступа</label>
            <select
              value={tokenScope}
              onChange={(e) => setTokenScope(e.target.value)}
              className="w-full mt-0.5 px-2.5 py-1.5 text-xs rounded-lg bg-slate-950 border border-slate-700 text-slate-100"
            >
              <option value="all">Полный доступ (1С + API заявок)</option>
              <option value="1c">Только 1С (/api/v1/1c/*)</option>
              <option value="ui">Только Swagger / API заявок</option>
            </select>
          </div>
          <div>
            <label className="text-[11px] text-slate-400">Срок действия</label>
            <select
              value={tokenExpiresDays}
              onChange={(e) => setTokenExpiresDays(e.target.value)}
              className="w-full mt-0.5 px-2.5 py-1.5 text-xs rounded-lg bg-slate-950 border border-slate-700 text-slate-100"
            >
              <option value="">Бессрочный</option>
              <option value="30">30 дней</option>
              <option value="90">90 дней</option>
              <option value="365">365 дней</option>
            </select>
          </div>
          <button
            type="button"
            onClick={async () => {
              if (!tokenName.trim()) return;
              const created = await api.createToken({
                name: tokenName.trim(),
                scope: tokenScope,
                expires_days: tokenExpiresDays ? Number(tokenExpiresDays) : null,
              });
              setCreatedTokenValue(created.token);
              setCopiedToken(false);
              setTokens(await api.listTokens());
            }}
            className="px-3.5 py-1.5 rounded-lg bg-emerald-600 hover:bg-emerald-500 text-white text-xs font-medium inline-flex items-center justify-center gap-1.5 cursor-pointer"
          >
            <Plus className="w-3.5 h-3.5" /> Создать Bearer-токен
          </button>
        </div>

        {createdTokenValue && (
          <div className="p-3 rounded-lg bg-emerald-500/10 border border-emerald-500/40 space-y-1.5">
            <div className="text-xs font-semibold text-emerald-300">
              Новый токен создан — скопируйте его сейчас (повторный показ невозможен):
            </div>
            <div className="flex flex-wrap items-center gap-2">
              <code className="flex-1 px-2.5 py-1.5 rounded bg-slate-950 border border-emerald-500/30 text-xs font-mono text-emerald-200 break-all">
                {createdTokenValue}
              </code>
              <button
                type="button"
                onClick={async () => {
                  await navigator.clipboard.writeText(createdTokenValue);
                  setCopiedToken(true);
                  setTimeout(() => setCopiedToken(false), 2500);
                }}
                className="px-3 py-1.5 rounded-lg bg-emerald-600 hover:bg-emerald-500 text-white text-xs inline-flex items-center gap-1 cursor-pointer"
              >
                <Copy className="w-3.5 h-3.5" /> {copiedToken ? "Скопировано!" : "Копировать"}
              </button>
            </div>
          </div>
        )}

        {tokens.length > 0 && (
          <div className="overflow-x-auto border border-slate-800 rounded-lg">
            <table className="w-full text-xs text-left">
              <thead className="bg-slate-950/70 text-slate-400 border-b border-slate-800">
                <tr>
                  <th className="px-3 py-2">Название</th>
                  <th className="px-3 py-2">Права</th>
                  <th className="px-3 py-2">Префикс</th>
                  <th className="px-3 py-2">Создан / Срок</th>
                  <th className="px-3 py-2">Использован</th>
                  <th className="px-3 py-2 text-right">Действие</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-800/70">
                {tokens.map((t) => (
                  <tr key={t.id}>
                    <td className="px-3 py-2 font-medium text-slate-100">{t.name}</td>
                    <td className="px-3 py-2 font-mono text-sky-300">{t.scope}</td>
                    <td className="px-3 py-2 font-mono text-slate-400">{t.token_prefix}…</td>
                    <td className="px-3 py-2 text-slate-400">
                      {new Date(t.created_at).toLocaleDateString("ru-RU")}
                      {t.expires_at ? ` → ${new Date(t.expires_at).toLocaleDateString("ru-RU")}` : " (бесср.)"}
                    </td>
                    <td className="px-3 py-2 text-slate-400">
                      {t.last_used_at ? new Date(t.last_used_at).toLocaleString("ru-RU") : "Ещё не использовался"}
                    </td>
                    <td className="px-3 py-2 text-right">
                      <button
                        type="button"
                        onClick={async () => {
                          await api.deleteToken(t.id);
                          setTokens(await api.listTokens());
                        }}
                        className="px-2 py-1 rounded bg-rose-500/15 hover:bg-rose-500/25 text-rose-300 border border-rose-500/30 text-[11px] inline-flex items-center gap-1 cursor-pointer"
                      >
                        <Trash2 className="w-3 h-3" /> Отозвать
                      </button>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </div>

      {/* IMAP */}
      <div className="bg-slate-900 border border-slate-800 rounded-xl p-4 space-y-3">
        <div className="flex items-center justify-between">
          <div className="text-xs font-semibold text-slate-200 flex items-center gap-1.5">
            <Mail className="w-4 h-4 text-sky-400" /> Почтовый IMAP-приёмник
          </div>
          <label className="inline-flex items-center gap-2 text-xs text-slate-200 cursor-pointer">
            <input
              type="checkbox"
              checked={settings.imap.enabled}
              onChange={(e) =>
                setSettings({ ...settings, imap: { ...settings.imap, enabled: e.target.checked } })
              }
            />
            Включить опрос IMAP
          </label>
        </div>

        <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-3">
          <div>
            <label className="text-[11px] text-slate-400">IMAP-сервер (Host)</label>
            <input
              value={settings.imap.host}
              onChange={(e) => setSettings({ ...settings, imap: { ...settings.imap, host: e.target.value } })}
              placeholder="imap.yandex.ru"
              className="w-full mt-0.5 px-2.5 py-1.5 text-xs rounded-lg bg-slate-950 border border-slate-700 text-slate-100"
            />
          </div>
          <div>
            <label className="text-[11px] text-slate-400">Шифрование (SSL / TLS) и порт</label>
            <div className="flex gap-1.5 mt-0.5">
              <select
                value={settings.imap.security_mode || (settings.imap.use_ssl ? "ssl" : "none")}
                onChange={(e) => {
                  const mode = e.target.value;
                  const nextPort =
                    mode === "ssl" && (settings.imap.port === 143 || !settings.imap.port)
                      ? 993
                      : mode !== "ssl" && settings.imap.port === 993
                      ? 143
                      : settings.imap.port;
                  setSettings({
                    ...settings,
                    imap: {
                      ...settings.imap,
                      security_mode: mode,
                      use_ssl: mode === "ssl",
                      port: nextPort,
                    },
                  });
                }}
                className="w-2/3 px-2 py-1.5 text-xs rounded-lg bg-slate-950 border border-slate-700 text-slate-100"
              >
                <option value="ssl">SSL / TLS (993)</option>
                <option value="starttls">STARTTLS (143)</option>
                <option value="none">Без шифр. (143)</option>
              </select>
              <input
                type="number"
                value={settings.imap.port}
                onChange={(e) =>
                  setSettings({ ...settings, imap: { ...settings.imap, port: Number(e.target.value) } })
                }
                className="w-1/3 px-2 py-1.5 text-xs rounded-lg bg-slate-950 border border-slate-700 text-slate-100"
              />
            </div>
          </div>
          <div>
            <label className="text-[11px] text-slate-400">Логин (email)</label>
            <input
              value={settings.imap.username}
              onChange={(e) =>
                setSettings({ ...settings, imap: { ...settings.imap, username: e.target.value } })
              }
              placeholder="orders@company.ru"
              className="w-full mt-0.5 px-2.5 py-1.5 text-xs rounded-lg bg-slate-950 border border-slate-700 text-slate-100"
            />
          </div>
          <div>
            <label className="text-[11px] text-slate-400">
              Пароль почты {settings.secrets_status.imap_password ? "(задан)" : "(не задан)"}
            </label>
            <input
              type="password"
              value={imapPassword}
              onChange={(e) => setImapPassword(e.target.value)}
              placeholder={
                settings.secrets_status.imap_password
                  ? "•••••• (оставьте пустым чтобы не менять)"
                  : "Введите пароль приложения..."
              }
              className="w-full mt-0.5 px-2.5 py-1.5 text-xs rounded-lg bg-slate-950 border border-slate-700 text-slate-100"
            />
          </div>
          <div>
            <label className="text-[11px] text-slate-400">Папка IMAP</label>
            <input
              value={settings.imap.folder}
              onChange={(e) =>
                setSettings({ ...settings, imap: { ...settings.imap, folder: e.target.value } })
              }
              className="w-full mt-0.5 px-2.5 py-1.5 text-xs rounded-lg bg-slate-950 border border-slate-700 text-slate-100"
            />
          </div>
          <div>
            <label className="text-[11px] text-slate-400">Интервал опроса (сек)</label>
            <input
              type="number"
              min={5}
              max={3600}
              value={settings.imap.poll_interval_sec}
              onChange={(e) =>
                setSettings({
                  ...settings,
                  imap: { ...settings.imap, poll_interval_sec: Number(e.target.value) },
                })
              }
              className="w-full mt-0.5 px-2.5 py-1.5 text-xs rounded-lg bg-slate-950 border border-slate-700 text-slate-100"
            />
          </div>
          <div className="sm:col-span-2">
            <label className="text-[11px] text-slate-400">
              Белый список отправителей (email или домен через запятую; пусто — все)
            </label>
            <input
              value={allowedSendersText}
              onChange={(e) => setAllowedSendersText(e.target.value)}
              placeholder="partner.ru, logist@client.ru"
              className="w-full mt-0.5 px-2.5 py-1.5 text-xs rounded-lg bg-slate-950 border border-slate-700 text-slate-100"
            />
          </div>
        </div>

        <div className="flex flex-wrap items-center justify-between gap-2 pt-1">
          <label className="inline-flex items-center gap-2 text-xs text-slate-300 cursor-pointer">
            <input
              type="checkbox"
              checked={settings.imap.mark_seen}
              onChange={(e) =>
                setSettings({ ...settings, imap: { ...settings.imap, mark_seen: e.target.checked } })
              }
            />
            Отмечать прочитанными (если выкл. — читает только через BODY.PEEK без изменения статуса писем)
          </label>
        </div>

        <div className="flex items-center justify-between pt-2">
          <div className="flex items-center gap-3">
            <button
              onClick={async () => {
                const senders = allowedSendersText
                  .split(",")
                  .map((s) => s.trim())
                  .filter(Boolean);
                const updated = await api.saveImap({
                  ...settings.imap,
                  allowed_senders: senders,
                  password: imapPassword || null,
                });
                setImapPassword("");
                setSettings(await api.getSettings());
                setImapTest(await api.testImap());
                void updated;
              }}
              className="px-3 py-1.5 rounded-lg bg-slate-800 hover:bg-slate-700 text-xs text-slate-200 border border-slate-700 cursor-pointer"
            >
              Сохранить и проверить подключение
            </button>
            {imapTest && (
              <span className={`text-xs ${imapTest.ok ? "text-emerald-400" : "text-rose-400"}`}>
                {imapTest.ok
                  ? `Успех! Писем в папке: ${imapTest.messages_in_folder}`
                  : `Ошибка: ${imapTest.error}`}
              </span>
            )}
          </div>
          <button
            onClick={async () => {
              const senders = allowedSendersText
                .split(",")
                .map((s) => s.trim())
                .filter(Boolean);
              await api.saveImap({
                ...settings.imap,
                allowed_senders: senders,
                password: imapPassword || null,
              });
              setImapPassword("");
              setSettings(await api.getSettings());
              notifySaved("Настройки IMAP");
            }}
            className="px-3.5 py-1.5 rounded-lg bg-sky-600 hover:bg-sky-500 text-white text-xs inline-flex items-center gap-1.5 cursor-pointer"
          >
            <Save className="w-3.5 h-3.5" /> Сохранить IMAP
          </button>
        </div>
      </div>

      {/* Address Engine & OCR */}
      <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
        <div className="bg-slate-900 border border-slate-800 rounded-xl p-4 space-y-3">
          <div className="text-xs font-semibold text-slate-200">Движок адресов (DaData / ФИАС ФНС)</div>
          <div className="space-y-2">
            <div>
              <label className="text-[11px] text-slate-400">Режим DaData</label>
              <select
                value={settings.address.dadata_mode}
                onChange={(e) =>
                  setSettings({
                    ...settings,
                    address: { ...settings.address, dadata_mode: e.target.value },
                  })
                }
                className="w-full mt-0.5 px-2.5 py-1.5 text-xs rounded-lg bg-slate-950 border border-slate-700 text-slate-100"
              >
                <option value="clean_auto">Авто-стандартизация DaData (/clean, fallback на /suggest и ФИАС)</option>
                <option value="suggest_hybrid">Гибрид DaData (/suggest в воркере до 10 000/сут + fallback ФИАС)</option>
                <option value="suggest_ui_only">Только подсказки в Web UI (воркер идёт через ФИАС ФНС / кэш)</option>
                <option value="disabled">Полностью автономно (кэш + локальный ГАР)</option>
              </select>
            </div>
            <div className="grid grid-cols-1 sm:grid-cols-2 gap-2">
              <div>
                <label className="text-[11px] text-slate-400">
                  DaData API-ключ{" "}
                  <span className={settings.secrets_status.dadata_api_key ? "text-emerald-400" : "text-amber-400"}>
                    {settings.secrets_status.dadata_api_key ? "(задан)" : "(не задан)"}
                  </span>
                </label>
                <input
                  type="password"
                  value={dadataApiKey}
                  onChange={(e) => {
                    const val = e.target.value;
                    setDadataApiKey(val);
                    if (val.trim() && settings.address.dadata_mode === "suggest_ui_only") {
                      setSettings({
                        ...settings,
                        address: {
                          ...settings.address,
                          dadata_mode: dadataSecretKey.trim() ? "clean_auto" : "suggest_hybrid",
                          prefer_dadata: true,
                        },
                      });
                    }
                  }}
                  placeholder={
                    settings.secrets_status.dadata_api_key
                      ? "•••••• (оставьте пустым чтобы не менять)"
                      : "Token из кабинета DaData..."
                  }
                  className="w-full mt-0.5 px-2.5 py-1.5 text-xs rounded-lg bg-slate-950 border border-slate-700 text-slate-100"
                />
              </div>
              <div>
                <label className="text-[11px] text-slate-400">
                  DaData Secret-ключ (для /clean){" "}
                  <span className={settings.secrets_status.dadata_secret_key ? "text-emerald-400" : "text-slate-500"}>
                    {settings.secrets_status.dadata_secret_key ? "(задан)" : "(опционально)"}
                  </span>
                </label>
                <input
                  type="password"
                  value={dadataSecretKey}
                  onChange={(e) => {
                    const val = e.target.value;
                    setDadataSecretKey(val);
                    if (val.trim() && (settings.address.dadata_mode === "suggest_ui_only" || settings.address.dadata_mode === "suggest_hybrid")) {
                      setSettings({
                        ...settings,
                        address: { ...settings.address, dadata_mode: "clean_auto", prefer_dadata: true },
                      });
                    }
                  }}
                  placeholder={
                    settings.secrets_status.dadata_secret_key
                      ? "•••••• (оставьте пустым чтобы не менять)"
                      : "X-Secret для /clean (необязателен для /suggest)"
                  }
                  className="w-full mt-0.5 px-2.5 py-1.5 text-xs rounded-lg bg-slate-950 border border-slate-700 text-slate-100"
                />
              </div>
            </div>
            <div className="grid grid-cols-3 gap-2">
              <div>
                <label className="text-[11px] text-slate-400">Лимит DaData/сут</label>
                <input
                  type="number"
                  value={settings.address.dadata_daily_limit}
                  onChange={(e) =>
                    setSettings({
                      ...settings,
                      address: { ...settings.address, dadata_daily_limit: Number(e.target.value) },
                    })
                  }
                  className="w-full mt-0.5 px-2 py-1.5 text-xs rounded bg-slate-950 border border-slate-700 text-slate-100"
                />
              </div>
              <div>
                <label className="text-[11px] text-slate-400">Порог pg_trgm</label>
                <input
                  type="number"
                  step="0.05"
                  value={settings.address.pg_trgm_threshold}
                  onChange={(e) =>
                    setSettings({
                      ...settings,
                      address: { ...settings.address, pg_trgm_threshold: Number(e.target.value) },
                    })
                  }
                  className="w-full mt-0.5 px-2 py-1.5 text-xs rounded bg-slate-950 border border-slate-700 text-slate-100"
                />
              </div>
              <div>
                <label className="text-[11px] text-slate-400">Авто-аппрув</label>
                <input
                  type="number"
                  step="0.05"
                  value={settings.address.auto_approve_threshold}
                  onChange={(e) =>
                    setSettings({
                      ...settings,
                      address: { ...settings.address, auto_approve_threshold: Number(e.target.value) },
                    })
                  }
                  className="w-full mt-0.5 px-2 py-1.5 text-xs rounded bg-slate-950 border border-slate-700 text-slate-100"
                />
              </div>
            </div>

            <div className="space-y-1.5 pt-1 border-t border-slate-800/80">
              <label className="flex items-center gap-2 text-xs text-slate-200 cursor-pointer">
                <input
                  type="checkbox"
                  checked={settings.address.prefer_dadata ?? true}
                  onChange={(e) =>
                    setSettings({
                      ...settings,
                      address: { ...settings.address, prefer_dadata: e.target.checked },
                    })
                  }
                />
                Приоритетно проверять адреса через DaData до ФИАС ФНС (формат 1С без г.о./вн.тер.г.)
              </label>
              <label className="flex items-center gap-2 text-xs text-slate-200 cursor-pointer">
                <input
                  type="checkbox"
                  checked={settings.address.use_fias_public_api}
                  onChange={(e) =>
                    setSettings({
                      ...settings,
                      address: { ...settings.address, use_fias_public_api: e.target.checked },
                    })
                  }
                />
                Использовать публичный ФИАС/ГАР ФНС (fallback при отсутствии/ошибке DaData)
              </label>
              <label className="flex items-center gap-2 text-xs text-slate-200 cursor-pointer">
                <input
                  type="checkbox"
                  checked={settings.address.auto_enrich_city}
                  onChange={(e) =>
                    setSettings({
                      ...settings,
                      address: { ...settings.address, auto_enrich_city: e.target.checked },
                    })
                  }
                />
                Автоматически дописывать город/регион (по словарю и контексту файла)
              </label>
              <label className="flex items-center gap-2 text-xs text-slate-200 cursor-pointer">
                <input
                  type="checkbox"
                  checked={settings.address.auto_send_to_1c}
                  onChange={(e) =>
                    setSettings({
                      ...settings,
                      address: { ...settings.address, auto_send_to_1c: e.target.checked },
                    })
                  }
                />
                Сразу переводить в «Готова для 1С» (без ручного статуса «На проверке»)
              </label>
              <div className="grid grid-cols-2 gap-2">
                <div>
                  <label className="text-[11px] text-slate-400">Город по умолчанию (hint)</label>
                  <input
                    value={settings.address.default_city_hint}
                    onChange={(e) =>
                      setSettings({
                        ...settings,
                        address: { ...settings.address, default_city_hint: e.target.value },
                      })
                    }
                    placeholder="Напр.: г. Москва"
                    className="w-full mt-0.5 px-2 py-1 text-xs rounded bg-slate-950 border border-slate-700 text-slate-100"
                  />
                </div>
                <div>
                  <label className="text-[11px] text-slate-400">Регион по умолчанию</label>
                  <input
                    value={settings.address.default_region_hint}
                    onChange={(e) =>
                      setSettings({
                        ...settings,
                        address: { ...settings.address, default_region_hint: e.target.value },
                      })
                    }
                    placeholder="Напр.: Московская область"
                    className="w-full mt-0.5 px-2 py-1 text-xs rounded bg-slate-950 border border-slate-700 text-slate-100"
                  />
                </div>
              </div>
            </div>
          </div>
          {dadataTest && (
            <div
              className={`p-2.5 rounded-lg border text-[11px] space-y-1 ${
                dadataTest.ok
                  ? "bg-emerald-500/10 border-emerald-500/30 text-emerald-300"
                  : "bg-rose-500/10 border-rose-500/30 text-rose-300"
              }`}
            >
              <div>
                /suggest: {dadataTest.suggest_ok ? "OK" : "не работает"} • /clean:{" "}
                {dadataTest.clean_ok ? "OK" : dadataTest.secret_key_configured ? "ошибка" : "ключ не задан"}
              </div>
              {dadataTest.sample_clean && <div>Пример (/clean): {dadataTest.sample_clean}</div>}
              {!dadataTest.sample_clean && dadataTest.sample_suggest && (
                <div>Пример (/suggest): {dadataTest.sample_suggest}</div>
              )}
              {dadataTest.error && <div className="text-amber-300">{dadataTest.error}</div>}
            </div>
          )}
          <div className="flex flex-wrap items-center justify-between gap-2 pt-1">
            <div className="flex flex-wrap items-center gap-2">
              <button
                onClick={async () => {
                  await api.saveAddressSettings({
                    ...settings.address,
                    dadata_api_key: dadataApiKey || null,
                    dadata_secret_key: dadataSecretKey || null,
                  });
                  setDadataApiKey("");
                  setDadataSecretKey("");
                  setSettings(await api.getSettings());
                  setDadataTest(await api.testDadata());
                }}
                className="px-3 py-1.5 rounded-lg bg-slate-800 hover:bg-slate-700 text-xs text-slate-200 border border-slate-700 cursor-pointer"
              >
                Сохранить и проверить DaData
              </button>
              {(settings.secrets_status.dadata_api_key || settings.secrets_status.dadata_secret_key) && (
                <button
                  onClick={async () => {
                    await api.saveAddressSettings({
                      ...settings.address,
                      clear_dadata_keys: true,
                    });
                    setDadataApiKey("");
                    setDadataSecretKey("");
                    setDadataTest(null);
                    setSettings(await api.getSettings());
                    notifySaved("Сброс ключей DaData (БД)");
                  }}
                  className="px-2.5 py-1.5 rounded-lg bg-slate-950 hover:bg-slate-800 text-[11px] text-slate-400 border border-slate-800 cursor-pointer"
                >
                  Очистить ключи из БД
                </button>
              )}
            </div>
            <button
              onClick={async () => {
                await api.saveAddressSettings({
                  ...settings.address,
                  dadata_api_key: dadataApiKey || null,
                  dadata_secret_key: dadataSecretKey || null,
                });
                setDadataApiKey("");
                setDadataSecretKey("");
                setSettings(await api.getSettings());
                notifySaved("Настройки адресов и DaData");
              }}
              className="px-3.5 py-1.5 rounded-lg bg-sky-600 hover:bg-sky-500 text-white text-xs inline-flex items-center gap-1.5 cursor-pointer"
            >
              <Save className="w-3.5 h-3.5" /> Сохранить адреса
            </button>
          </div>
        </div>

        <div className="bg-slate-900 border border-slate-800 rounded-xl p-4 space-y-3">
          <div className="text-xs font-semibold text-slate-200">Парсинг PDF и OCR (CPU)</div>
          <div className="space-y-2">
            <div>
              <label className="text-[11px] text-slate-400">OCR движок для сканов</label>
              <select
                value={settings.ocr.engine}
                onChange={(e) =>
                  setSettings({ ...settings, ocr: { ...settings.ocr, engine: e.target.value } })
                }
                className="w-full mt-0.5 px-2.5 py-1.5 text-xs rounded-lg bg-slate-950 border border-slate-700 text-slate-100"
              >
                <option value="auto">Auto (RapidOCR Cyrillic → fallback Tesseract rus)</option>
                <option value="rapidocr">RapidOCR (ONNX PP-OCR Cyrillic)</option>
                <option value="tesseract">Tesseract OCR (rus)</option>
              </select>
            </div>
            <div className="grid grid-cols-2 gap-2">
              <div>
                <label className="text-[11px] text-slate-400">DPI рендеринга</label>
                <input
                  type="number"
                  value={settings.ocr.dpi}
                  onChange={(e) =>
                    setSettings({ ...settings, ocr: { ...settings.ocr, dpi: Number(e.target.value) } })
                  }
                  className="w-full mt-0.5 px-2 py-1.5 text-xs rounded bg-slate-950 border border-slate-700 text-slate-100"
                />
              </div>
              <div>
                <label className="text-[11px] text-slate-400">Мин. символов текста</label>
                <input
                  type="number"
                  value={settings.ocr.min_text_chars_per_page}
                  onChange={(e) =>
                    setSettings({
                      ...settings,
                      ocr: { ...settings.ocr, min_text_chars_per_page: Number(e.target.value) },
                    })
                  }
                  className="w-full mt-0.5 px-2 py-1.5 text-xs rounded bg-slate-950 border border-slate-700 text-slate-100"
                />
              </div>
            </div>
            <div>
              <label className="text-[11px] text-slate-400">
                Парсить заявки с датой отправления не ранее (ДД.ММ.ГГГГ, пусто — без фильтра)
              </label>
              <input
                value={settings.ocr.min_order_date || ""}
                onChange={(e) =>
                  setSettings({
                    ...settings,
                    ocr: { ...settings.ocr, min_order_date: e.target.value },
                  })
                }
                placeholder="01.12.2026"
                className="w-full mt-0.5 px-2.5 py-1.5 text-xs rounded bg-slate-950 border border-slate-700 text-slate-100 font-mono"
              />
            </div>
          </div>
          <button
            onClick={async () => {
              await api.saveOcrSettings(settings.ocr);
              notifySaved("Настройки OCR");
            }}
            className="px-3.5 py-1.5 rounded-lg bg-sky-600 hover:bg-sky-500 text-white text-xs inline-flex items-center gap-1.5 cursor-pointer"
          >
            <Save className="w-3.5 h-3.5" /> Сохранить OCR
          </button>
        </div>
      </div>

      {/* Retention Policy */}
      <div className="bg-slate-900 border border-slate-800 rounded-xl p-4 space-y-3">
        <div className="flex items-center justify-between">
          <div className="text-xs font-semibold text-slate-200 flex items-center gap-1.5">
            <Clock className="w-4 h-4 text-sky-400" /> Срок хранения заявок и автоочистка (по мере появления новых)
          </div>
          <label className="inline-flex items-center gap-2 text-xs text-slate-200 cursor-pointer">
            <input
              type="checkbox"
              checked={settings.retention.enabled}
              onChange={(e) =>
                setSettings({
                  ...settings,
                  retention: { ...settings.retention, enabled: e.target.checked },
                })
              }
            />
            Включить автоудаление
          </label>
        </div>

        <div className="grid grid-cols-1 md:grid-cols-3 gap-3 items-end">
          <div>
            <label className="text-[11px] text-slate-400">Срок хранения заявок (дней)</label>
            <input
              type="number"
              min={1}
              max={3650}
              value={settings.retention.retention_days}
              onChange={(e) =>
                setSettings({
                  ...settings,
                  retention: { ...settings.retention, retention_days: Number(e.target.value) },
                })
              }
              className="w-full mt-0.5 px-2.5 py-1.5 text-xs rounded-lg bg-slate-950 border border-slate-700 text-slate-100"
            />
          </div>
          <div className="md:col-span-2 text-[11px] text-slate-400">
            По умолчанию 14 дней. При появлении новых заявок (из почты или загрузки) и в фоновом цикле воркера заявки старше выбранного срока удаляются с диска и из БД (кэш ФИАС и профили таблиц не затрагиваются).
          </div>
        </div>

        <div className="flex flex-wrap items-center justify-between gap-2 pt-1">
          <div className="flex items-center gap-2">
            <button
              onClick={async () => {
                await api.saveRetentionSettings(settings.retention);
                notifySaved("Настройки хранения заявок");
              }}
              className="px-3.5 py-1.5 rounded-lg bg-sky-600 hover:bg-sky-500 text-white text-xs inline-flex items-center gap-1.5 cursor-pointer"
            >
              <Save className="w-3.5 h-3.5" /> Сохранить хранение
            </button>
            <button
              onClick={async () => {
                const res = await api.runRetentionCleanup();
                setCleanupMsg(
                  `Удалено: заявок ${res.deleted_orders}, вложений ${res.deleted_attachments}, писем ${res.deleted_emails}, файлов ${res.deleted_files}.`
                );
              }}
              className="px-3 py-1.5 rounded-lg bg-slate-800 hover:bg-slate-700 text-slate-200 border border-slate-700 text-xs inline-flex items-center gap-1.5 cursor-pointer"
            >
              <Trash2 className="w-3.5 h-3.5 text-rose-400" /> Очистить устаревшие сейчас
            </button>
          </div>
          {cleanupMsg && <span className="text-xs text-emerald-300">{cleanupMsg}</span>}
        </div>
      </div>
    </div>
  );
};
