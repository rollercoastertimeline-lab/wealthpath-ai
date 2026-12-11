"""Public, read-only semantic retrieval. No private documents enter this index."""
import io
import json
import threading
from concurrent.futures import ThreadPoolExecutor
from html.parser import HTMLParser
from pathlib import Path

import numpy as np
import requests

from config import ROOT

BASE = ROOT / "knowledge_base"
MODEL = "sentence-transformers/all-MiniLM-L6-v2"
LOCK = threading.Lock()


class MainText(HTMLParser):
    def __init__(self):
        super().__init__()
        self.active = False
        self.skip = False
        self.parts = []

    def handle_starttag(self, tag, attrs):
        if tag == "main":
            self.active = True
        if tag in {"script", "style"}:
            self.skip = True

    def handle_endtag(self, tag):
        if tag == "main":
            self.active = False
        if tag in {"script", "style"}:
            self.skip = False

    def handle_data(self, data):
        if self.active and not self.skip and data.strip():
            self.parts.append(data.strip())


def chunks(text, size=145, overlap=30):
    words = text.split()
    for start in range(0, len(words), size - overlap):
        if len(words[start:]) >= 12:
            yield " ".join(words[start:start + size])
        if start + size >= len(words):
            break


def extract(path):
    if path.suffix.lower() == ".pdf":
        from pypdf import PdfReader
        reader = PdfReader(io.BytesIO(path.read_bytes()))
        for page, content in enumerate(reader.pages, 1):
            yield page, content.extract_text() or ""
    else:
        yield None, path.read_text(encoding="utf-8")


def download(source, path):
    response = requests.get(source["url"], timeout=18, headers={"User-Agent": "WealthPathAI education project"})
    response.raise_for_status()
    if path.suffix == ".pdf":
        if not response.content.startswith(b"%PDF"):
            raise ValueError("Source did not return a PDF.")
        path.write_bytes(response.content)
    else:
        parser = MainText()
        parser.feed(response.text)
        if len(" ".join(parser.parts).split()) < 25:
            raise ValueError("Source did not return extractable main text.")
        path.write_text("\n".join(parser.parts), encoding="utf-8")


def embedder():
    from sentence_transformers import SentenceTransformer
    return SentenceTransformer(MODEL, device="cpu")


def build(model, refresh=False):
    import faiss
    directory = BASE / "downloads"
    directory.mkdir(exist_ok=True)
    sources = json.loads((BASE / "sources.json").read_text(encoding="utf-8"))
    notes = json.loads((BASE / "source_notes.json").read_text(encoding="utf-8"))

    def prepare(source):
        path = directory / source["file"]
        try:
            if refresh or not path.exists():
                download(source, path)
            document = [{**source, "page": page, "text": text, "origin": "Original document"}
                        for page, content in extract(path) for text in chunks(content)]
            if document:
                return document, None
            reason = "no extractable passages"
        except Exception as exc:
            reason = type(exc).__name__
        fallback = [{**source, **note, "origin": "WealthPath source summary"}
                    for note in notes.get(source["file"], [])]
        detail = "indexed source summaries" if fallback else "source unavailable"
        return fallback, f"{source['title']}: {reason}; {detail}"

    passages, warnings = [], []
    with ThreadPoolExecutor(max_workers=4) as pool:
        for document, warning in pool.map(prepare, sources):
            passages.extend(document)
            if warning:
                warnings.append(warning)
    if not passages:
        raise RuntimeError("No public documents could be indexed. " + "; ".join(warnings))
    vectors = np.ascontiguousarray(model.encode([row["text"] for row in passages],
                                               normalize_embeddings=True), dtype="float32")
    index = faiss.IndexFlatIP(vectors.shape[1])
    index.add(vectors)
    # Vectors and their metadata share one file to keep rebuilds consistent.
    output = BASE / "index"
    output.mkdir(exist_ok=True)
    temporary = output / "public.tmp"
    with temporary.open("wb") as file:
        np.savez_compressed(file, vectors=vectors, metadata=json.dumps(passages), warnings=json.dumps(warnings))
    temporary.replace(output / "public.npz")
    return index, passages, warnings


def load(model):
    import faiss
    path = BASE / "index" / "public.npz"
    with LOCK:
        if not path.exists():
            return build(model)
        with np.load(path, allow_pickle=False) as saved:
            vectors = saved["vectors"]
            passages = json.loads(saved["metadata"].item())
            warnings = json.loads(saved["warnings"].item())
        index = faiss.IndexFlatIP(vectors.shape[1])
        index.add(vectors)
        return index, passages, warnings


def search(model, knowledge, query, limit=4):
    index, passages, _ = knowledge
    vector = np.ascontiguousarray(model.encode([query], normalize_embeddings=True), dtype="float32")
    scores, positions = index.search(vector, min(limit * 4, index.ntotal))
    hits, used_pages = [], set()
    for score, position in zip(scores[0], positions[0]):
        if position < 0 or score < 0.28:
            continue
        row = passages[int(position)]
        page_key = (row["url"], row["page"])
        if page_key in used_pages:
            continue
        used_pages.add(page_key)
        notice = row["url"] + (f"#page={row['page']}" if row["page"] else "")
        hits.append({**row, "url": notice, "similarity": round(float(score), 3)})
        if len(hits) == limit:
            break
    return hits

