"""Bounded, read-only Hugging Face catalog. Never use client-supplied download URLs."""
from collections import OrderedDict
from concurrent.futures import ThreadPoolExecutor
import gzip
import json
import re
import ssl
import threading
import time
from urllib.error import HTTPError, URLError
from urllib.parse import quote, urlencode, urlsplit
from urllib.request import build_opener, HTTPRedirectHandler, HTTPSHandler, Request

from hardware import estimate, FITS

BASE = "https://huggingface.co"
REPO = re.compile(r"[\w-][\w.-]{0,95}/[\w-][\w.-]{0,95}", re.ASCII)
FILE = re.compile(r"[\w-][\w. +()-]{0,185}\.gguf", re.I | re.ASCII)
QUANT = re.compile(r"(?:^|[. _-])((?:I?Q[1-8]|TQ[12])(?:_[A-Z0-9]+)*|BF16|F16|FP16)\.gguf$", re.I)
UNRELATED = re.compile(r"embed|rerank|whisper|clip\b|diffusion|text-to-|image-to-|audio|speech|vision|multimodal|(?:^|[-_ /])(?:tts|vl|asr|lora|mmproj)(?:\b|_)", re.I)
ARCH = re.compile(r"llama|qwen\d+(?:moe)?|gemma\d*|phi\d+|mistral\d*|smollm\d*|lfm\d*|minicpm\d*|deepseek\d*|granite\d*|stablelm|starcoder\d*|gpt2|gptneox|falcon|olmo\d*|exaone\d*|internlm\d*|bitnet|nemotron|yi|bloom")
SORT = {"popular": "trendingScore", "downloads": "downloads", "likes": "likes",
        "size": "downloads", "recent": "lastModified", "best": "downloads"}
CATEGORIES = {"recommended": "", "trending": "", "coding": "coder", "reasoning": "reason",
              "general": "instruct", "tiny": "", "recent": ""}
pool = ThreadPoolExecutor(max_workers=6)
cooldown = 0


class Problem(Exception):
    def __init__(self, code, message):
        super().__init__(message)
        self.code = code


def check_url(url):
    parsed = urlsplit(url)
    host = parsed.hostname or ""
    if (parsed.scheme != "https" or parsed.username is not None or parsed.port not in (None, 443)
            or not (host == "huggingface.co" or host.endswith((".huggingface.co", ".hf.co", ".xethub.hf.co")))):
        raise Problem(502, "Untrusted Hugging Face destination.")


class Redirects(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        check_url(newurl)
        return super().redirect_request(req, fp, code, msg, headers, newurl)


tls = ssl.create_default_context()


def fetch(url, offset=0):
    global cooldown
    check_url(url)
    if time.monotonic() < cooldown:
        raise Problem(429, "Hugging Face rate limit reached. Try again in a few minutes.")
    headers = {"User-Agent": "Hybrid-LLM/1.0", "Accept-Encoding": "identity"}
    if url.startswith(BASE + "/api/"):
        headers["Accept-Encoding"] = "gzip"
    if offset:
        headers["Range"] = f"bytes={offset}-"
    try:
        return build_opener(Redirects(), HTTPSHandler(context=tls)).open(Request(url, headers=headers), timeout=15)
    except HTTPError as error:
        if error.code == 429:
            delay = error.headers.get("Retry-After", "")
            cooldown = time.monotonic() + (min(600, int(delay)) if delay.isdigit() else 120)
            raise Problem(429, "Hugging Face is rate limiting requests. Try again later.")
        raise Problem(502, f"Hugging Face returned HTTP {error.code}. Try again or refresh the catalog.")
    except (URLError, OSError):
        raise Problem(503, "Cannot reach Hugging Face. Check your connection or browse Installed.")


# Keep only processed metadata. Coalesce simultaneous reads of the same resource.
locks = [threading.Lock() for _ in range(32)]
cache = OrderedDict()
cache_lock = threading.Lock()


def cached(key, read, ttl=600):
    with locks[hash(key) % len(locks)]:
        with cache_lock:
            old = cache.get(key)
        if old and old[0] > time.monotonic():
            return old[1]
        try:
            result = read()
        except Problem:
            if old and old[0] + 3600 > time.monotonic():
                return old[1]
            raise
        with cache_lock:
            cache[key] = time.monotonic() + ttl, result
            cache.move_to_end(key)
            if len(cache) > 384:
                cache.popitem(last=False)
        return result


def metadata(url):
    with fetch(url) as response:
        if response.headers.get("Content-Encoding") == "gzip":
            with gzip.GzipFile(fileobj=response) as decoded:
                body = decoded.read(8_000_001)
        else:
            body = response.read(8_000_001)
        if len(body) > 8_000_000:
            raise Problem(502, "Hugging Face metadata exceeded the size limit.")
        return json.loads(body), response.headers.get("Link", "")


def candidate(row):
    repo = row.get("id", "")
    if (not REPO.fullmatch(repo) or ".." in repo or row.get("gated") or row.get("disabled")
            or row.get("private") or row.get("pipeline_tag") != "text-generation"
            or UNRELATED.search(repo + " " + " ".join(row.get("tags", [])))):
        return False
    return not oversized(repo)


def eligible(row):
    info = row.get("gguf") or {}
    total = info.get("total")
    return (candidate(row) and type(total) is int and 0 < total <= 4_000_000_000
            and ARCH.fullmatch(info.get("architecture") or ""))


def oversized(label):
    return any(float(n) > 4 for n in re.findall(r"(\d+(?:\.\d+)?)[bB](?![a-zA-Z])", label))


def purpose(row):
    text = (row["id"] + " " + " ".join(row.get("tags", []))).lower()
    if re.search(r"cod(?:e|ing)|programming", text):
        return "Coding"
    if re.search(r"reason|think|math|deepseek-r1|logic|qwq", text):
        return "Reasoning"
    if re.search(r"instruct|chat|conversation|assistant", text):
        return "Instruction"
    return "General"


def parse_model(row):
    if not eligible(row) or not re.fullmatch("[a-f0-9]{40}", row.get("sha", "")):
        return None
    info = row["gguf"]
    variants = []
    for item in row.get("siblings", []):
        file = item.get("rfilename", "")
        size = item.get("size")
        match = QUANT.search(file)
        if (not match or not FILE.fullmatch(file) or ".." in file or UNRELATED.search(file)
                or re.search(r"-\d+-of-\d+|(?:^|[-_.])(?:draft|adapter|imatrix|mtp)[-_.]", file, re.I)
                or oversized(file)
                or type(size) is not int or not info["total"] / 8 <= size <= info["total"] * 2.5 + 32_000_000):
            continue
        digest = (item.get("lfs") or {}).get("sha256")
        if digest and not re.fullmatch(r"[a-f0-9]{64}", digest):
            continue
        variants.append(dict(file=file, size=size, quant=match[1].upper(), sha256=digest))
    if not variants:
        return None
    family = info["architecture"]
    use = purpose(row)
    license_id = next((t[8:] for t in row.get("tags", []) if t.startswith("license:")), "Unspecified")
    languages = [t for t in row.get("tags", []) if re.fullmatch("[a-z]{2}", t)]
    task = {"Coding": "Code generation", "Reasoning": "Reasoning and problem solving",
            "Instruction": "Instruction following and chat", "General": "General text generation"}[use]
    description = f"{task} · {family}" + (" · " + ", ".join(languages[:4]).upper() if languages else "")
    return dict(id=row["id"], revision=row["sha"], family=family, params=info["total"], use=use,
                context=info.get("context_length"), license=license_id, description=description,
                likes=row.get("likes"), downloads=row.get("downloads"), updated=row.get("lastModified"),
                variants=sorted(variants, key=lambda v: v["size"]))


def model(repo):
    if not REPO.fullmatch(repo) or ".." in repo:
        raise Problem(400, "Invalid repository.")
    def read():
        row, _ = metadata(f"{BASE}/api/models/{repo}?blobs=true")
        if row.get("id") == repo:
            return parse_model(row)
    return cached(repo, read)


def artifact(repo, file, revision):
    data = model(repo)
    if data and data["revision"] == revision:
        for variant in data["variants"]:
            if variant["file"] == file:
                return dict(variant, repo=repo, revision=revision, params=data["params"],
                            url=f"{BASE}/{repo}/resolve/{revision}/{quote(file)}")
    raise Problem(409, "This variant is unavailable or changed. Refresh the catalog.")


def card(repo):
    data = model(repo)
    if not data:
        raise Problem(404, "Model unavailable.")
    def read():
        with fetch(f"{BASE}/{repo}/raw/{data['revision']}/README.md") as response:
            return response.read(98000).decode("utf-8", "replace")
    return dict(text=cached("card:" + repo + data["revision"], read))


def rated(data, hardware):
    variants = []
    for variant in data["variants"]:
        memory, fit, explanation = estimate(variant["size"], hardware)
        variants.append(dict(variant, memory=memory, fit=fit, explanation=explanation))
    def preference(v):
        preferred = ["Q5_K_M", "Q4_K_M", "Q6_K", "Q8_0", "Q4_0", "Q3_K_M"]
        quant = v["quant"]
        return FITS.index(v["fit"]), preferred.index(quant) if quant in preferred else 9, v["size"]
    pick = min(variants, key=preference)
    return dict(data, variants=variants, recommended=pick["file"])


def candidates(url):
    rows, link = metadata(url)
    match = re.search(r'<(https://huggingface\.co/api/models\?[^>]+)>; rel="next"', link)
    entries = []
    for row in rows:
        if not candidate(row):
            continue
        # Names help prioritize requests only. Detail records must pass eligible().
        hint = re.search(r"(\d+(?:\.\d+)?)([bm])(?:$|[-_.])", row["id"], re.I)
        size = float(hint[1]) * (1e6 if hint[2].lower() == "m" else 1e9) if hint else None
        entries.append((row["id"], size, purpose(row)))
    return entries, match[1] if match else None


def search(query, hardware):
    category = query.get("category", "recommended")
    sort = query.get("sort", "best")
    term = query.get("q", "").strip()
    page = query.get("page", "0.0")
    if (category not in CATEGORIES or sort not in SORT or len(term) > 100
            or not re.fullmatch(r"\d{1,2}\.\d{1,2}", page) or int(page.split(".")[0]) > 30):
        raise Problem(400, "Invalid search options.")
    order = {"trending": "trendingScore", "recent": "lastModified"}.get(category, "downloads")
    params = dict(filter="gguf", pipeline_tag="text-generation", sort=order if sort == "best" else SORT[sort],
                  limit=90, expand=["tags", "pipeline_tag", "gated"])
    if term or CATEGORIES[category]:
        params["search"] = term or CATEGORIES[category]
    url = BASE + "/api/models?" + urlencode(params, doseq=True)
    batch, start = map(int, page.split("."))
    # Only follow cursors issued by the Hub. Cache each batch independently.
    for i in range(batch + 1):
        if not url:
            return dict(models=[], next=None)
        entries, url = cached(url, lambda: candidates(url))
    if sort == "best":
        target = 1e9 if category == "tiny" else 4e9
        entries = sorted(entries, key=lambda entry: entry[1] is None or entry[1] >= target)
    ids = [repo for repo, hint, use in entries
           if (category != "tiny" or hint is None or hint < 1e9)
           and (category != "coding" or use == "Coding")
           and (category != "reasoning" or use == "Reasoning")
           and (category != "general" or use in ("General", "Instruction"))]
    following = f"{batch+1}.0" if url and batch < 30 else None
    if len(ids) > start + 6:
        following = f"{batch}.{start+6}"
    results, errors = [], []
    pending = [pool.submit(model, repo) for repo in ids[start:start+6]]
    for future in pending:
        try:
            item = future.result()
        except (OSError, ValueError, TypeError, KeyError, Problem) as error:
            errors.append(error if isinstance(error, Problem) else Problem(502, "Could not read repository metadata."))
            continue
        if item and (category != "tiny" or item["params"] < 1e9):
            results.append(rated(item, hardware))
    if errors and not results:
        raise errors[0]
    if sort == "best" and category == "recommended":
        results.sort(key=lambda m: (min(FITS.index(v["fit"]) for v in m["variants"]), m["use"] == "General"))
    if sort == "size":
        results.sort(key=lambda m: next(v["size"] for v in m["variants"] if v["file"] == m["recommended"]))
    return dict(models=results, next=following, warning=str(errors[0]) if errors else "")
