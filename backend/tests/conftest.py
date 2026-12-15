import hashlib
import re

import pymupdf
import pytest


def make_manual(path, fault_rows=None):
    """A small synthetic drive manual: headings, running header, a ruled fault table."""
    fault_rows = fault_rows or [
        ["Fault", "Description", "Remedy"],
        ["F1", "Overcurrent", "Check motor cable for short circuit. Increase ramp-up time."],
        ["F2", "Overvoltage", "Check supply voltage. Increase ramp-down time."],
        ["F3", "Undervoltage", "Check the supply voltage and wiring."],
    ]
    doc = pymupdf.open()
    page = doc.new_page()
    page.insert_text((72, 72), "1 Installation", fontsize=16)
    page.insert_text((72, 110), "Mount the converter vertically with 100 mm clearance above and below.")
    page.insert_text((72, 130), "Ensure the cooling fan is not obstructed by cables or dust.")
    page = doc.new_page()
    page.insert_text((72, 72), "2 Faults", fontsize=16)
    top, widths = 100, [72, 130, 230, 540]
    for r, row in enumerate(fault_rows):
        y0, y1 = top + r * 40, top + (r + 1) * 40
        for c, cell in enumerate(row):
            rect = pymupdf.Rect(widths[c], y0, widths[c + 1], y1)
            page.draw_rect(rect)
            page.insert_textbox(rect + (3, 3, -3, -3), cell, fontsize=9)
    doc.set_toc([[1, "1 Installation", 1], [1, "2 Faults", 2]])
    doc.save(str(path))
    doc.close()
    return path


@pytest.fixture
def manual_pdf(tmp_path):
    return make_manual(tmp_path / "demo.pdf")


class FakeEmbedder:
    """Deterministic bag-of-words vectors so tests need no model download."""
    dim = 64

    def _vec(self, text):
        v = [0.0] * self.dim
        for word in re.findall(r"[a-z0-9]+", text.lower()):
            v[int(hashlib.md5(word.encode()).hexdigest(), 16) % self.dim] += 1.0
        norm = sum(x * x for x in v) ** 0.5 or 1.0
        return [x / norm for x in v]

    def documents(self, texts):
        return [self._vec(t) for t in texts]

    def query(self, text):
        return self._vec(text)


class FakeReranker:
    def scores(self, query, texts):
        words = set(re.findall(r"[a-z0-9]+", query.lower()))
        return [float(len(words & set(re.findall(r"[a-z0-9]+", t.lower())))) for t in texts]
