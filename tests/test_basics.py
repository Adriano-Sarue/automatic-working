import io

import pytest

from app import config, extract, mathcheck, questions, storage
from conftest import SAMPLE, make_docx, make_pdf


def test_mathcheck_safe():
    assert mathcheck.evaluate("2+3*4") == 14
    assert mathcheck.evaluate("sqrt(16)+2^3") == 12
    for bad in ("__import__('os').system('echo x')", "open('/etc/passwd')", "().__class__", "9**9**9", "a+1"):
        with pytest.raises(Exception):
            mathcheck.evaluate(bad)
    assert mathcheck.verify("2+3*4", "14")["status"] == "ok"
    assert mathcheck.verify("2+3*4", "15")["status"] == "divergente"
    assert mathcheck.verify("1/4", "0,25 m")["status"] == "ok"
    assert mathcheck.verify(None, "3")["status"] == "nao_verificavel"


def test_json_from_text():
    assert questions.json_from_text('```json\n{"a": [1,2,],}\n```') == {"a": [1, 2]}
    assert questions.json_from_text('Claro! {"a": "x } y"} fim') == {"a": "x } y"}
    with pytest.raises(ValueError):
        questions.json_from_text("sem json")


def test_extract_txt_docx_pdf_image(tmp_path, env):
    t = tmp_path / "a.txt"; t.write_text(SAMPLE, encoding="utf-8")
    r = extract.extract(t, "txt", tmp_path / "w1")
    assert "planeta" in r["pages"][0]["text"]
    d = tmp_path / "a.docx"; make_docx(d)
    r = extract.extract(d, "docx", tmp_path / "w2")
    assert "Mercúrio" in r["pages"][0]["text"]
    p = tmp_path / "a.pdf"; make_pdf(p)
    r = extract.extract(p, "pdf", tmp_path / "w3")
    assert "planeta" in r["pages"][0]["text"] and not r["pages"][0]["scanned"]
    from PIL import Image
    im = tmp_path / "a.png"; Image.new("RGB", (300, 200), "white").save(im)
    r = extract.extract(im, "image", tmp_path / "w4")
    assert r["pages"][0]["scanned"] and (tmp_path / "w4" / "pages" / "p1.png").exists()


def test_sniff_rejects_fake_files():
    assert not extract.sniff(b"MZ\x90\x00", ".pdf")
    assert not extract.sniff(b"not a zip", ".docx")
    assert extract.sniff(b"%PDF-1.4", ".pdf")


def test_local_detection():
    pages = [{"n": 1, "text": SAMPLE}]
    qs = questions.detect_local(pages)
    assert [q["number"] for q in qs] == ["1", "2", "3", "4", "5"]
    assert qs[0]["type"] == "objetiva" and len(qs[0]["alternatives"]) == 4


def test_config_never_exposes_keys(env):
    config.update({"providers": {"groq": {"api_key": "gsk_SECRETSECRETSECRET1234", "enabled": True}}})
    pub = config.public_view(config.load())
    assert "SECRET" not in str(pub)
    assert pub["providers"]["groq"]["has_key"] and pub["providers"]["groq"]["key_hint"].endswith("1234")
    config.update({"providers": {"groq": {"api_key": ""}}})   # vazio mantém
    assert config.load()["providers"]["groq"]["api_key"].startswith("gsk_")
    config.update({"providers": {"groq": {"clear_key": True}}})
    assert config.load()["providers"]["groq"]["api_key"] == ""
    p = storage.data_dir() / "config.json"
    assert oct(p.stat().st_mode)[-3:] == "600"


def test_docx_equations_are_extracted(tmp_path, env):
    import docx
    from lxml import etree
    d = docx.Document()
    d.add_paragraph("1. Resolva a equação abaixo:")
    p = d.add_paragraph()
    M = "http://schemas.openxmlformats.org/officeDocument/2006/math"
    xml = (f'<m:oMath xmlns:m="{M}"><m:f><m:num><m:r><m:t>x+1</m:t></m:r></m:num>'
           f'<m:den><m:r><m:t>2</m:t></m:r></m:den></m:f><m:r><m:t>=3</m:t></m:r></m:oMath>')
    p._p.append(etree.fromstring(xml))
    f = tmp_path / "eq.docx"; d.save(f)
    r = extract.extract(f, "docx", tmp_path / "w")
    assert "x+1" in r["pages"][0]["text"] and "=3" in r["pages"][0]["text"]
