import React, { useState } from "react";
import { Check, Copy, ExternalLink, Filter, Server } from "lucide-react";

const FILTER_EXAMPLES = [
  {
    title: "Все заявки для 1С (включая «На проверке»)",
    path: "/api/v1/1c/orders?after_seq=0&limit=50&include_needs_review=true",
    auth: "X-API-Key / Bearer",
    note: "Без include_needs_review=true отдаются только ready_for_1c и error_1c; каждая заявка содержит items (все строки файла) и row_guid.",
  },
  {
    title: "Фильтр по ИНН заказчика",
    path: "/api/v1/1c/orders?after_seq=0&inn=7718980630&include_needs_review=true",
    auth: "X-API-Key / Bearer",
    note: "Ищет ИНН как в шапке документа, так и в строках (колонка 1 эталона).",
  },
  {
    title: "Фильтр по точной дате отгрузки",
    path: "/api/v1/1c/orders?after_seq=0&departure_date=04.12.2026&include_needs_review=true",
    auth: "X-API-Key / Bearer",
    note: "Принимает форматы ДД.ММ.ГГГГ и YYYY-MM-DD.",
  },
  {
    title: "Фильтр по диапазону дат отгрузки",
    path: "/api/v1/1c/orders?after_seq=0&departure_date_from=01.12.2026&departure_date_to=31.12.2026&include_needs_review=true",
    auth: "X-API-Key / Bearer",
    note: "Отбирает заявки, у которых хотя бы одна строка попадает в интервал [from..to].",
  },
  {
    title: "Фильтр по адресу (любая сторона / погрузка / выгрузка)",
    path: "/api/v1/1c/orders?after_seq=0&origin_address=%D0%9C%D0%BE%D1%81%D0%BA%D0%B2%D0%B0&dest_address=%D0%A1%D0%B0%D0%BD%D0%BA%D1%82-%D0%9F%D0%B5%D1%82%D0%B5%D1%80%D0%B1%D1%83%D1%80%D0%B3&include_needs_review=true",
    auth: "X-API-Key / Bearer",
    note: "Доступны: address (погрузка или выгрузка), origin_address (погрузка), dest_address (выгрузка). В URL кириллицу кодируйте в UTF-8 (%D0...).",
  },
  {
    title: "Точный запрос по GUID заявки или GUID строки",
    path: "/api/v1/1c/orders?order_guid=550e8400-e29b-41d4-a716-446655440000&include_needs_review=true",
    auth: "X-API-Key / Bearer",
    note: "Аналогично поддерживается ?row_guid=<UUID> для поиска документа по конкретной строке ТЧ.",
  },
  {
    title: "Список заявок по документам (Web UI / Swagger / отчёты)",
    path: "/api/v1/orders?inn=7718980630&departure_date_from=01.12.2026&limit=50&offset=0",
    auth: "Bearer / Cookie",
    note: "1 элемент ответа = 1 входящий файл/документ (число подходящих строк — в items_count; статус очереди — GET /api/v1/orders/stats).",
  },
  {
    title: "Построчный список рейсов/строк таблицы (для многострочных Excel/PDF)",
    path: "/api/v1/orders/items?limit=50&offset=0",
    auth: "Bearer / Cookie",
    note: "Отдаёт строки таблицы плоским списком (по 50 строк на страницу, например из 607-строчного Excel). Поддерживает фильтры inn, departure_date*, address, row_guid, order_guid.",
  },
  {
    title: "Выгрузка эталонного 15-колоночного Excel с GUID",
    path: "/api/v1/orders/export-canonical.xlsx?inn=7718980630&include_guids=true",
    auth: "Bearer / Cookie",
    note: "Принимает те же фильтры (inn, departure_date*, address, status, order_guid, row_guid).",
  },
];

export const OneCPage: React.FC = () => {
  const [copiedIdx, setCopiedIdx] = useState<number | null>(null);
  const origin = typeof window !== "undefined" ? window.location.origin : "http://127.0.0.1:8080";
  const host = typeof window !== "undefined" ? window.location.hostname : "127.0.0.1";
  const port =
    typeof window !== "undefined" && window.location.port
      ? window.location.port
      : typeof window !== "undefined" && window.location.protocol === "https:"
      ? "443"
      : "80";

  const bslSnippet = `// Регламентное задание 1С:Предприятие (Pull по фильтрам + GUID + ACK)
ПоследнийSeq = Константы.ГК_ПоследнийSeqЗаявки.Получить();

Соединение = Новый HTTPСоединение("${host}", ${port});
// Пример фильтрации по ИНН, периоду отгрузки и адресу (кириллицу в 1С обязательно кодируем в URL):
ПараметрыФильтра =
    "?after_seq=" + Формат(ПоследнийSeq, "ЧГ=0")
    + "&limit=50"
    + "&include_needs_review=true" // уберите, если нужны только проверенные (ready_for_1c)
    // + "&inn=" + "7718980630"
    // + "&departure_date_from=" + "01.12.2026"
    // + "&departure_date_to=" + "31.12.2026"
    // + "&address=" + КодироватьСтроку("Москва", СпособКодированияСтроки.КодировкаURL)
    ;

Запрос = Новый HTTPЗапрос("/api/v1/1c/orders" + ПараметрыФильтра);
Запрос.Заголовки.Вставить("X-API-Key", ПолучитьКлючИзБезопасногоХранилища());

Ответ = Соединение.Получить(Запрос);
Если Ответ.КодСостояния = 200 Тогда
    Чтение = Новый ЧтениеJSON;
    Чтение.УстановитьСтроку(Ответ.ПолучитьBodyКакСтроку());
    Данные = ПрочитатьJSON(Чтение);

    РезультатыACK = Новый Массив;
    Для Каждого Заявка Из Данные.items Цикл
        Попытка
            // GUID заявки: Заявка.order_guid (== Заявка.id)
            // GUID каждой строки таблицы: СтрокаТЧ.row_guid (== СтрокаТЧ.id)
            // Контактная информация БСП (РаботаСАдресами / МуниципальныеРайоны):
            ЗаписьJSON = Новый ЗаписьJSON;
            ЗаписьJSON.УстановитьСтроку();
            ЗаписатьJSON(ЗаписьJSON, Заявка.bsp_address);
            СтрокаАдресаБСП = ЗаписьJSON.Закрыть();

            Док = СоздатьЗаказПокупателя(Заявка, СтрокаАдресаБСП);
            РезультатыACK.Добавить(Новый Структура("order_id,status,external_1c_guid,external_1c_number",
                Заявка.order_guid, "imported", Строка(Док.УникальныйИдентификатор()), Док.Номер));
        Исключение
            РезультатыACK.Добавить(Новый Структура("order_id,status,error_message",
                Заявка.order_guid, "error", ОписаниеОшибки()));
        КонецПопытки;
    КонецЦикла;

    Если РезультатыACK.Количество() > 0 Тогда
        ЗапросACK = Новый HTTPЗапрос("/api/v1/1c/orders/ack");
        ЗапросACK.Заголовки.Вставить("X-API-Key", ПолучитьКлючИзБезопасногоХранилища());
        ЗапросACK.Заголовки.Вставить("Content-Type", "application/json");
        ЗаписьACK = Новый ЗаписьJSON;
        ЗаписьACK.УстановитьСтроку();
        ЗаписатьJSON(ЗаписьACK, Новый Структура("results", РезультатыACK));
        ЗапросACK.УстановитьТелоИзСтроки(ЗаписьACK.Закрыть());
        Соединение.ОтправитьДляОбработки(ЗапросACK);
    КонецЕсли;

    Константы.ГК_ПоследнийSeqЗаявки.Установить(Данные.next_seq);
КонецЕсли;`;

  const copyText = (text: string, idx: number) => {
    navigator.clipboard?.writeText(text);
    setCopiedIdx(idx);
    setTimeout(() => setCopiedIdx(null), 1500);
  };

  return (
    <div className="space-y-5 max-w-5xl">
      <div>
        <h1 className="text-xl font-semibold text-slate-100">Интеграция с 1С и документация API (OpenAPI 3.0.2 + БСП)</h1>
        <p className="text-xs text-slate-400">
          Все эндпоинты и модели OpenAPI полностью документированы на русском языке (`nullable: true` без `anyOf null`) для 1С:Предприятие.
        </p>
      </div>

      <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
        <a
          href="/openapi.json"
          target="_blank"
          rel="noreferrer"
          className="p-4 rounded-xl bg-slate-900 border border-slate-800 hover:border-sky-500/40 flex items-center justify-between"
        >
          <div>
            <div className="text-sm font-medium text-slate-100">Схема OpenAPI 3.0.2 (JSON на русском)</div>
            <div className="text-xs text-slate-400 font-mono">/openapi.json</div>
          </div>
          <ExternalLink className="w-4 h-4 text-sky-400" />
        </a>
        <a
          href="/docs"
          target="_blank"
          rel="noreferrer"
          className="p-4 rounded-xl bg-slate-900 border border-slate-800 hover:border-sky-500/40 flex items-center justify-between"
        >
          <div>
            <div className="text-sm font-medium text-slate-100">Интерактивная документация Swagger UI (на русском)</div>
            <div className="text-xs text-slate-400 font-mono">/docs</div>
          </div>
          <ExternalLink className="w-4 h-4 text-sky-400" />
        </a>
      </div>

      <div className="bg-slate-900 border border-slate-800 rounded-xl p-4 space-y-3 text-xs text-slate-300">
        <div className="font-semibold text-slate-100 flex items-center gap-1.5">
          <Server className="w-4 h-4 text-sky-400" /> Жизненный цикл заявки, статусы и забор в 1С
        </div>
        <ol className="list-decimal pl-5 space-y-1">
          <li>
            <strong>Входящие и разбор:</strong> письма из IMAP / ручная загрузка приводятся к 15-колоночному шаблону, каждому документу присваивается <code className="text-emerald-300">order_guid</code> и каждой строке — <code className="text-emerald-300">row_guid</code>.
          </li>
          <li>
            <strong>Что означает статус «На проверке» (<code className="text-amber-300">needs_review</code>):</strong> некоторые адреса/поля распознаны с уверенностью ниже порога или требуют подтверждения дома в ГАР ФНС. По умолчанию 1С забирает только <code className="text-sky-300">ready_for_1c</code> («Готова для 1С»), но если передать <code className="text-sky-300">?include_needs_review=true</code> или включить автоотправку в «Настройках», 1С заберёт все заявки сразу без ручной проверки.
          </li>
          <li>
            <strong>Забор в 1С и подтверждение ACK:</strong> 1С вызывает <code className="text-sky-300">GET /api/v1/1c/orders</code> (по курсору <code className="text-sky-300">after_seq</code>, <code className="text-sky-300">GUID</code> или фильтрам) и отправляет результат в <code className="text-sky-300">POST /api/v1/1c/orders/ack</code> → заявка получает статус <code className="text-emerald-300">Выгружена в 1С</code>.
          </li>
          <li>
            <strong>Автоочистка по сроку давности (Retention):</strong> заявки старше заданного срока (по умолчанию <strong>14 дней</strong>) автоматически удаляются из БД и диска по мере поступления новых (кэш ФИАС и профили сохраняются).
          </li>
        </ol>
      </div>

      <div className="bg-slate-900 border border-slate-800 rounded-xl p-4 space-y-3 text-xs text-slate-300">
        <div className="font-semibold text-slate-100 flex items-center gap-1.5">
          <Filter className="w-4 h-4 text-emerald-400" /> Готовые примеры запросов с фильтрами (URL и curl)
        </div>
        <div className="grid grid-cols-1 gap-2">
          {FILTER_EXAMPLES.map((ex, idx) => {
            const fullUrl = `${origin}${ex.path}`;
            const curlCmd =
              ex.auth.startsWith("X-API-Key")
                ? `curl -H "X-API-Key: <TOKEN>" "${fullUrl}"`
                : `curl -H "Authorization: Bearer <TOKEN>" "${fullUrl}"`;
            return (
              <div key={ex.title} className="p-2.5 rounded-lg bg-slate-950/80 border border-slate-800 space-y-1">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <span className="font-medium text-slate-100">{ex.title}</span>
                  <div className="flex items-center gap-1.5">
                    <span className="text-[10px] font-mono text-slate-400">{ex.auth}</span>
                    <button
                      type="button"
                      onClick={() => copyText(fullUrl, idx * 2)}
                      className="px-2 py-0.5 rounded bg-slate-800 hover:bg-slate-700 text-sky-300 text-[10px] inline-flex items-center gap-1 cursor-pointer"
                    >
                      {copiedIdx === idx * 2 ? <Check className="w-3 h-3 text-emerald-400" /> : <Copy className="w-3 h-3" />}
                      URL
                    </button>
                    <button
                      type="button"
                      onClick={() => copyText(curlCmd, idx * 2 + 1)}
                      className="px-2 py-0.5 rounded bg-slate-800 hover:bg-slate-700 text-emerald-300 text-[10px] inline-flex items-center gap-1 cursor-pointer"
                    >
                      {copiedIdx === idx * 2 + 1 ? <Check className="w-3 h-3 text-emerald-400" /> : <Copy className="w-3 h-3" />}
                      curl
                    </button>
                  </div>
                </div>
                <div className="font-mono text-[11px] text-sky-300 break-all">{fullUrl}</div>
                <div className="text-[11px] text-slate-400">{ex.note}</div>
              </div>
            );
          })}
        </div>
      </div>

      <div className="bg-slate-900 border border-slate-800 rounded-xl p-4 space-y-3 text-xs text-slate-300">
        <div className="font-semibold text-slate-100">Справочник методов и параметров API (для 1С и внешних интеграций)</div>
        <div className="p-2.5 rounded-lg bg-sky-500/10 border border-sky-500/30 text-sky-200">
          <strong>Где взять Bearer-токен:</strong> перейдите в <strong>«Настройки → Bearer / API-токены»</strong> и нажмите «Создать Bearer-токен» (право <code>all</code> работает и как <code>Authorization: Bearer ...</code> в Swagger <code>/docs</code> / API, и в <code>X-API-Key</code> для 1С). Статический ключ из файла <code>secrets/onec_api_key</code> также продолжает работать.
        </div>
        <div className="overflow-x-auto">
          <table className="w-full text-left border-collapse">
            <thead className="bg-slate-950/80 text-slate-400 border-b border-slate-800">
              <tr>
                <th className="px-2.5 py-2">Метод и URL</th>
                <th className="px-2.5 py-2">Авторизация</th>
                <th className="px-2.5 py-2">Параметры / фильтры и назначение</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-800/70">
              <tr>
                <td className="px-2.5 py-2 font-mono text-sky-300 whitespace-nowrap">GET /api/v1/1c/orders</td>
                <td className="px-2.5 py-2 font-mono text-slate-400">X-API-Key</td>
                <td className="px-2.5 py-2">
                  Пакет заявок для 1С (с <code>order_guid</code>, <code>row_guid</code> и <code>bsp_address</code>).
                  Фильтры: <code>after_seq</code>, <code>limit</code>, <code>include_needs_review</code>, <code>order_guid</code>, <code>row_guid</code>, <code>inn</code>, <code>departure_date</code>, <code>departure_date_from</code>, <code>departure_date_to</code>, <code>address</code>, <code>origin_address</code>, <code>dest_address</code>.
                </td>
              </tr>
              <tr>
                <td className="px-2.5 py-2 font-mono text-emerald-300 whitespace-nowrap">POST /api/v1/1c/orders/ack</td>
                <td className="px-2.5 py-2 font-mono text-slate-400">X-API-Key</td>
                <td className="px-2.5 py-2">
                  Подтверждение загрузки в 1С (<code>results: [&#123;order_id, status: "imported"|"error", external_1c_guid, external_1c_number, error_message&#125;]</code>).
                </td>
              </tr>
              <tr>
                <td className="px-2.5 py-2 font-mono text-sky-300 whitespace-nowrap">GET /api/v1/orders</td>
                <td className="px-2.5 py-2 font-mono text-slate-400">Bearer / Cookie</td>
                <td className="px-2.5 py-2">
                  Поиск документов для Web UI и отчётов: <code>status</code>, <code>order_guid</code>, <code>row_guid</code>, <code>inn</code>, <code>departure_date*</code>, <code>address</code>, <code>q</code>.
                </td>
              </tr>
              <tr>
                <td className="px-2.5 py-2 font-mono text-sky-300 whitespace-nowrap">GET /api/v1/orders/items</td>
                <td className="px-2.5 py-2 font-mono text-slate-400">Bearer / Cookie</td>
                <td className="px-2.5 py-2">
                  Построчный список строк таблиц (1 запись = 1 строка/рейс из файла) с теми же фильтрами, <code>limit</code>, <code>offset</code>, <code>order_guid</code> и <code>row_guid</code>.
                </td>
              </tr>
              <tr>
                <td className="px-2.5 py-2 font-mono text-sky-300 whitespace-nowrap">GET /api/v1/orders/export-canonical.xlsx</td>
                <td className="px-2.5 py-2 font-mono text-slate-400">Bearer / Cookie</td>
                <td className="px-2.5 py-2">
                  Выгрузка эталонного 15-колоночного Excel (или <code>.csv</code>) по активным фильтрам; при <code>?include_guids=true</code> добавляет колонки <code>GUID заявки</code> и <code>GUID строки</code>.
                </td>
              </tr>
            </tbody>
          </table>
        </div>

        <div className="pt-1 text-[11px] text-slate-400 space-y-1">
          <div>
            <strong>Сокращения 1С МуниципальныеРайоны в адресах и БСП:</strong>{" "}
            <code>г.о.</code> (Городской округ), <code>м.р-н</code> (муниципальный район), <code>вн.тер.</code> / <code>вн.тер.г.</code> (Внутригородская территория),{" "}
            <code>м.о.</code> (Муниципальный округ), <code>г.п.</code> (Городское поселение), <code>вн.р-н</code> (Внутригородской район),{" "}
            <code>с.п.</code> (Сельское поселение), <code>меж.тер.</code> (Межселенная территория).
          </div>
          <div>
            <strong>Сокращения адресных элементов:</strong>{" "}
            НП — <code>г.</code>, <code>пгт</code>, <code>п.</code> (пос.), <code>дп</code>, <code>с.</code>, <code>д.</code>, <code>ст-ца</code>, <code>х.</code>, <code>нп</code>;{" "}
            УДС — <code>ул.</code>, <code>пр-кт</code> (просп.), <code>пр-д</code>, <code>пер.</code>, <code>пл.</code>, <code>наб.</code>, <code>б-р</code>, <code>ш.</code>, <code>линия</code>, <code>мкр.</code>, <code>кв-л</code>;{" "}
            здания/помещения — <code>д.</code>, <code>к.</code> (корп.), <code>стр.</code>, <code>соор.</code>, <code>влд.</code>, <code>кв.</code>, <code>комн.</code>, <code>пом.</code>, <code>оф.</code>, <code>эт.</code>
          </div>
        </div>
      </div>

      <div className="bg-slate-900 border border-slate-800 rounded-xl p-4 space-y-2">
        <div className="text-xs font-semibold text-slate-200">Пример кода для 1С:Предприятие (BSL)</div>
        <pre className="text-xs text-emerald-300 bg-slate-950 p-3 rounded-lg border border-slate-800 overflow-auto">
          {bslSnippet}
        </pre>
      </div>
    </div>
  );
};
