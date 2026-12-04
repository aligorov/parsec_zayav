from __future__ import annotations

import re

from bs4 import BeautifulSoup

from app.services.parsers.excel_parser import parse_html_string
from app.services.parsers.types import ParsedDocument, ParsedSheet

# Маркеры начала цитируемой переписки и подписи
_QUOTE_CUT_RE = re.compile(
    r"(?im)^("
    r"-{2,}\s*(?:original message|исходное сообщение|пересылаемое сообщение|forwarded message)"
    r"|from:\s+.+"
    r"|от:\s+.+"
    r"|sent:\s+.+"
    r"|отправлено:\s+.+"
    r"|в(?:о)?\s+(?:пн|вт|ср|чт|пт|сб|вс),?\s+\d{1,2}\s+\w+\.?\s+\d{4}"
    r"|\d{2}\.\d{2}\.\d{4},?\s+\d{2}:\d{2},?\s+.+?:"
    r"|с\s+уважением\s*[,!.]?"
    r"|best\s+regards\s*[,!.]?"
    r"|kind\s+regards\s*[,!.]?"
    r"|--\s*$"
    r")"
)

# Автоматические и сервисные письма, которые гарантированно НЕ являются заявками
_NOISE_SUBJECT_RE = re.compile(
    r"(?i)("
    r"измен[её]н\s+пароль"
    r"|добавлен\s+номер\s+телефона"
    r"|подтверждение\s+(?:почты|аккаунта|входа)"
    r"|вход\s+в\s+аккаунт"
    r"|security\s+alert"
    r"|уведомление\s+о\s+внесении\s+заказа\s+в\s+учетную\s+систему"
    r"|автоматическое\s+уведомление"
    r"|доверенност[иья]\s+на\s+\d"
    r"|out\s+of\s+office"
    r"|автоответ"
    r"|undelivered\s+mail|delivery\s+status\s+notification|mail\s+delivery"
    r")"
)

_NOISE_BODY_RE = re.compile(
    r"(?i)("
    r"если\s+это\s+не\s+вы,\s+измените\s+пароль"
    r"|восстановите\s+доступ\s+к\s+аккаунту"
    r"|заявка\s+принята\s+в\s+работу"
    r"|заказ\s+принят\s+в\s+работу"
    r"|не\s+отвечайте\s+на\s+это\s+письмо"
    r")"
)

# Сигналы реальной логистической заявки в свободном тексте письма
_SIGNAL_PATTERNS = [
    # 1. Адрес / маршрут / склад
    re.compile(
        r"(?i)(?:адрес\s+(?:погрузк|разгрузк|выгрузк|доставк)|погрузк[аиеу]|разгрузк[аиеу]|выгрузк[аиеу]|"
        r"рц\s+[а-яёa-z]|склад\s*[-–—]?\s*двер|ул\.|шоссе|ш\.|пр-т|проспект|пер\.|д\.\s*\d)"
    ),
    # 2. Транспорт / температура / объём груза
    re.compile(
        r"(?i)(?:\bтс\b|\bреф\b|рефрижератор|фур[аыу]|газел[ьи]|мороз|замороз|охлажд|"
        r"паллет|палет|\b\d+\s*(?:т\b|тонн|кг\b|п\.|пал\.?)|[+-]\s*\d{1,2}\s*[°сc]?)"
    ),
    # 3. Дата / время подачи
    re.compile(r"(?:\b\d{1,2}\.\d{2}(?:\.\d{2,4})?\b|\bна\s+\d{1,2}:\d{2}\b)"),
    # 4. Заказчик / клиент / заявка на перевозку
    re.compile(
        r"(?i)(?:необходимо\s+заказать|нужн[ао]\s+(?:машин|тс|доставк)|для\s+клиента|"
        r"грузополучател|покупател|заявк[аиу]\s+на\s+(?:доставк|перевозк|отгрузк|поставк)|"
        r"\bинн\s*[:№]?\s*\d{10,12})"
    ),
]


def strip_quoted_email_reply(text: str) -> str:
    """Отрезает цитируемую историю переписки (> ..., Original Message, подписи)."""
    if not text:
        return ""
    out_lines: list[str] = []
    for raw_line in text.splitlines():
        line = raw_line.strip()
        if not line:
            continue
        if line.startswith(">"):
            if out_lines:
                break
            continue
        if out_lines and _QUOTE_CUT_RE.match(line):
            break
        out_lines.append(line)
    return "\n".join(out_lines).strip()


def _html_to_plain_text(body_html: str) -> str:
    soup = BeautifulSoup(body_html, "lxml")
    for tag in soup(["script", "style", "head"]):
        tag.decompose()
    return soup.get_text("\n")


def is_likely_order_email_body(
    subject: str | None,
    body_text: str | None,
    body_html: str | None,
) -> bool:
    """Определяет, содержит ли тело письма (без вложений) реальную заявку, а не чат/уведомление."""
    subj = (subject or "").strip()
    if subj and _NOISE_SUBJECT_RE.search(subj):
        return False

    # HTML-таблица с минимум 2 строками (если это не подпись/верстка)
    if body_html and "<table" in body_html.lower():
        soup = BeautifulSoup(body_html, "lxml")
        for tbl in soup.find_all("table"):
            rows = tbl.find_all("tr")
            if len(rows) >= 2:
                tbl_text = tbl.get_text(" ", strip=True)
                if len(tbl_text) >= 40 and sum(1 for p in _SIGNAL_PATTERNS if p.search(tbl_text)) >= 2:
                    return True

    raw_text = (body_text or "").strip()
    if not raw_text and body_html:
        raw_text = _html_to_plain_text(body_html)

    cleaned = strip_quoted_email_reply(raw_text)
    if not cleaned:
        return False

    if _NOISE_BODY_RE.search(cleaned):
        return False

    # Короткие чат-ответы вроде «Готово», «Спасибо», «Принято»
    if len(cleaned) < 25:
        return False

    combined = f"{subj}\n{cleaned}" if subj else cleaned
    signal_hits = sum(1 for pat in _SIGNAL_PATTERNS if pat.search(combined))
    return signal_hits >= 2


def parse_email_body(body_html: str | None, body_text: str | None) -> ParsedDocument:
    if body_html and "<table" in body_html.lower():
        doc = parse_html_string(body_html, source_kind="email_html")
        if doc.sheets:
            return doc

    raw_text = (body_text or "").strip()
    if not raw_text and body_html:
        raw_text = _html_to_plain_text(body_html)

    cleaned = strip_quoted_email_reply(raw_text) or raw_text
    lines = [ln.strip() for ln in cleaned.splitlines() if ln.strip()]
    sheet = ParsedSheet(
        sheet_name="EmailBody",
        raw_grid=[[ln] for ln in lines[:80]],
        meta_lines=lines,
        source_kind="email_text",
        warnings=["Вложение отсутствует, использован текст письма"],
    )
    return ParsedDocument(detected_format="email_body", sheets=[sheet], full_text=cleaned)
