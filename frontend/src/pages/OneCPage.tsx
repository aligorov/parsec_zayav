import React from "react";
import { ExternalLink, Server } from "lucide-react";

const BSL_SNIPPET = `// Регламентное задание 1С:Предприятие (Pull по фильтрам + GUID + ACK)
ПоследнийSeq = Константы.ГК_ПоследнийSeqЗаявки.Получить();

Соединение = Новый HTTPСоединение("your-parser-host", 8080);
// Доступны фильтры: order_guid, row_guid, inn, departure_date, departure_date_from,
// departure_date_to, address, origin_address, dest_address, include_needs_review=true
URL = "/api/v1/1c/orders?after_seq=" + Формат(ПоследнийSeq, "ЧГ=0") + "&limit=50";
Запрос = Новый HTTPЗапрос(URL);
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

export const OneCPage: React.FC = () => {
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
            <strong>Автоочистка по сроку давности (Retention):</strong> заявки старше заданного срока (по умолчанию <strong>14 дней</strong>) автоматически удаляются из БД и диска по мере поступления новых (кэш ФИАС и профили таблиц сохраняются).
          </li>
        </ol>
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
                  Поиск заявок для Web UI и отчётов по тем же фильтрам: <code>status</code>, <code>order_guid</code>, <code>row_guid</code>, <code>inn</code>, <code>departure_date*</code>, <code>address</code>, <code>q</code>.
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
          {BSL_SNIPPET}
        </pre>
      </div>
    </div>
  );
};
