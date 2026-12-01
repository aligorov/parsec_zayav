import React from "react";

const STATUS_MAP: Record<string, { label: string; cls: string; tip: string }> = {
  needs_review: {
    label: "На проверке",
    cls: "bg-amber-500/15 text-amber-300 border-amber-500/30",
    tip: "Не все адреса/поля подтверждены по порогу уверенности ФИАС. 1С по умолчанию ждёт утверждения (или передайте ?include_needs_review=true).",
  },
  ready_for_1c: {
    label: "Готова для 1С",
    cls: "bg-sky-500/15 text-sky-300 border-sky-500/30",
    tip: "Заявка готова к забору в 1С через GET /api/v1/1c/orders по фильтрам и GUID.",
  },
  synced_to_1c: {
    label: "Выгружена в 1С",
    cls: "bg-emerald-500/15 text-emerald-300 border-emerald-500/30",
    tip: "1С подтвердила загрузку через ACK; хранится до автоочистки по сроку давности.",
  },
  error_1c: {
    label: "Ошибка 1С",
    cls: "bg-rose-500/15 text-rose-300 border-rose-500/30",
    tip: "1С вернула ошибку записи при ACK — откройте заявку для исправления.",
  },
  rejected: {
    label: "Отклонена",
    cls: "bg-slate-700/40 text-slate-400 border-slate-600/40",
    tip: "Отклонена оператором, в 1С не передаётся.",
  },
};

export const StatusBadge: React.FC<{ status: string }> = ({ status }) => {
  const item = STATUS_MAP[status] || { label: status, cls: "bg-slate-800 text-slate-300 border-slate-700", tip: "" };
  return (
    <span
      title={item.tip}
      className={`inline-flex items-center px-2.5 py-0.5 rounded-full text-xs font-medium border ${item.cls}`}
    >
      {item.label}
    </span>
  );
};
