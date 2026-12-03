import base64
import io
import sys
from pathlib import Path

import anthropic
from dotenv import load_dotenv
from pypdf import PdfReader, PdfWriter

MODEL = "claude-haiku-5-5"
MAX_TOKENS = 8000
PAGES_PER_CHUNK = 15

PROMPT = """Составь структурированный конспект этой части лекции в формате Markdown.
Разделы: темы (заголовки), определения, формулы (в LaTeX), ключевые идеи.
Пиши на языке лекции, только по содержимому документа, без выдумок.
Это фрагмент (страницы {start}-{end} из {total}); не добавляй общее введение и заключение."""


CARDS_PROMPT = """Ниже конспект лекции. Составь 15-20 карточек для самопроверки.
Основа карточек: определения и формулы из конспекта, без выдумок.
Формулы пиши в LaTeX ($...$ для строчных, $$...$$ для отдельных).
Формат строго для каждой карточки:

### Карточка N
**Вопрос:** ...

**Ответ:** ...

Пиши на языке конспекта. Больше ничего не выводи.

Конспект:
{notes}"""


TASKS_MODEL = "claude-sonnet-5-5"

TASKS_PROMPT = """Ниже конспект лекции. Составь 5 тренировочных задач по его материалу
с подробным пошаговым решением. Задачи должны опираться на определения и формулы
из конспекта и идти по нарастанию сложности.
Формулы пиши в LaTeX ($...$ для строчных, $$...$$ для отдельных).
Используй только стандартные команды, которые понимает KaTeX (например, \\cdot, \\frac,
\\nabla, \\partial, \\bar, \\sum, \\int, \\sqrt, \\vec, \\mathbf). Нестандартные команды,
собственные макросы (\\newcommand, \\def) и пакеты запрещены.
Формат строго для каждой задачи:

### Задача N
**Условие:** ...

**Решение:** ...

**Ответ:** ...

Пиши на языке конспекта. Больше ничего не выводи.

Конспект:
{notes}"""


def make_from_notes(md_path, prompt, suffix, model):
    load_dotenv()
    client = anthropic.Anthropic()
    notes = md_path.read_text(encoding="utf-8")
    response = client.messages.create(
        model=model,
        max_tokens=MAX_TOKENS,
        messages=[{"role": "user", "content": prompt.format(notes=notes)}],
    )
    text = "".join(b.text for b in response.content if b.type == "text")
    if response.stop_reason == "max_tokens":
        print("Внимание: ответ обрезан по max_tokens.")
    out = md_path.with_name(md_path.stem + suffix)
    out.write_text(text, encoding="utf-8")
    print(f"Готово: {out}")


def make_cards(md_path):
    make_from_notes(md_path, CARDS_PROMPT, "_cards.md", MODEL)


def make_tasks(md_path):
    make_from_notes(md_path, TASKS_PROMPT, "_tasks.md", TASKS_MODEL)


def chunks(pdf_path):
    reader = PdfReader(str(pdf_path))
    total = len(reader.pages)
    for start in range(0, total, PAGES_PER_CHUNK):
        end = min(start + PAGES_PER_CHUNK, total)
        writer = PdfWriter()
        for i in range(start, end):
            writer.add_page(reader.pages[i])
        buf = io.BytesIO()
        writer.write(buf)
        yield start + 1, end, total, buf.getvalue()


def summarize_chunk(client, start, end, total, pdf_bytes):
    data = base64.standard_b64encode(pdf_bytes).decode()
    response = client.messages.create(
        model=MODEL,
        max_tokens=MAX_TOKENS,
        messages=[{
            "role": "user",
            "content": [
                {"type": "document",
                 "source": {"type": "base64", "media_type": "application/pdf", "data": data}},
                {"type": "text",
                 "text": PROMPT.format(start=start, end=end, total=total)},
            ],
        }],
    )
    text = "".join(b.text for b in response.content if b.type == "text")
    if response.stop_reason == "max_tokens":
        print(f"Внимание: страницы {start}-{end} обрезаны по max_tokens "
              f"(уменьшите PAGES_PER_CHUNK).")
    return text


def main():
    if len(sys.argv) not in (2, 3):
        sys.exit("Использование:\n"
                 "  python summarize.py lecture.pdf\n"
                 "  python summarize.py notes.md [cards|tasks]")
    pdf = Path(sys.argv[1])
    if not pdf.is_file():
        sys.exit(f"Файл не найден: {pdf}")
    if pdf.suffix.lower() == ".md":
        mode = sys.argv[2] if len(sys.argv) == 3 else "cards"
        if mode == "cards":
            return make_cards(pdf)
        if mode == "tasks":
            return make_tasks(pdf)
        sys.exit("Режим должен быть cards или tasks")

    load_dotenv()  # ANTHROPIC_API_KEY из .env
    client = anthropic.Anthropic()

    parts = []
    for start, end, total, data in chunks(pdf):
        print(f"Страницы {start}-{end} из {total}...")
        parts.append(summarize_chunk(client, start, end, total, data))

    out = pdf.with_suffix(".md")
    out.write_text("\n\n---\n\n".join(parts), encoding="utf-8")
    print(f"Готово: {out}")


if __name__ == "__main__":
    main()
