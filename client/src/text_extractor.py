"""Извлечение текста из файлов (txt, md, csv, json, docx, xlsx, pdf, pptx)."""

import os
import json as json_lib


class TextExtractor:
    """Извлечение текста из документов с лимитом по длине."""

    def __init__(self, max_chars: int = 50000):
        self.max_chars = max_chars

    def extract(self, file_path: str) -> dict:
        """
        Определить тип файла и извлечь текст.
        Возвращает: { "text", "format", "metadata", "truncated", "original_size" }.
        """
        ext = os.path.splitext(file_path)[1].lower()
        result: dict = {
            "text": "",
            "format": ext.lstrip(".") if ext else "unknown",
            "metadata": {},
            "truncated": False,
            "original_size": 0,
        }

        text_parts: list[str] = []
        try:
            if ext in (".txt", ".md", ".csv", ".xml", ".html"):
                with open(file_path, encoding="utf-8", errors="replace") as f:
                    text_parts.append(f.read())
            elif ext == ".json":
                with open(file_path, encoding="utf-8", errors="replace") as f:
                    data = json_lib.load(f)
                text_parts.append(json_lib.dumps(data, ensure_ascii=False, indent=2))
            elif ext == ".xlsx":
                text_parts, result["metadata"] = self._extract_xlsx(file_path)
            elif ext == ".docx":
                text_parts, result["metadata"] = self._extract_docx(file_path)
            elif ext == ".pdf":
                text_parts, result["metadata"] = self._extract_pdf(file_path)
            elif ext == ".pptx":
                text_parts, result["metadata"] = self._extract_pptx(file_path)
            else:
                result["text"] = "[Бинарный файл, текст не извлечён]"
                result["format"] = "unknown"
                return result
        except Exception as e:
            result["text"] = f"[Ошибка извлечения: {e!s}]"
            return result

        full_text = "\n".join(text_parts)
        result["original_size"] = len(full_text)
        if len(full_text) > self.max_chars:
            result["text"] = full_text[: self.max_chars] + "\n[... обрезано ...]"
            result["truncated"] = True
        else:
            result["text"] = full_text
        return result

    @staticmethod
    def _extract_xlsx(file_path: str) -> tuple[list[str], dict]:
        import openpyxl
        wb = openpyxl.load_workbook(file_path, read_only=True, data_only=True)
        parts: list[str] = []
        sheet_names: list[str] = []
        total_rows = 0
        for sheet in wb.worksheets:
            sheet_names.append(sheet.title)
            rows = []
            for row in sheet.iter_rows(values_only=True):
                rows.append("\t".join(str(c) if c is not None else "" for c in row))
                total_rows += 1
            parts.append(f"=== {sheet.title} ===\n" + "\n".join(rows))
        wb.close()
        return parts, {"sheets": sheet_names, "rows": total_rows}

    @staticmethod
    def _extract_docx(file_path: str) -> tuple[list[str], dict]:
        from docx import Document
        doc = Document(file_path)
        paras = [p.text for p in doc.paragraphs]
        return ["\n".join(paras)], {"paragraphs": len(doc.paragraphs)}

    @staticmethod
    def _extract_pdf(file_path: str) -> tuple[list[str], dict]:
        import pdfplumber
        parts = []
        with pdfplumber.open(file_path) as pdf:
            for page in pdf.pages:
                t = page.extract_text()
                if t:
                    parts.append(t)
            return parts, {"pages": len(pdf.pages)}

    @staticmethod
    def _extract_pptx(file_path: str) -> tuple[list[str], dict]:
        from pptx import Presentation
        prs = Presentation(file_path)
        parts = []
        for slide in prs.slides:
            for shape in slide.shapes:
                if hasattr(shape, "text") and shape.text:
                    parts.append(shape.text)
        return ["\n".join(parts)], {"slides": len(prs.slides)}
