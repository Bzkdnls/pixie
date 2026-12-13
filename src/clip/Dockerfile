# syntax=docker/dockerfile:1
# CLIP beágyazó szolgáltatás – a lehető legkisebb image:
# - distroless Python futtatókörnyezet (nincs shell, pip, csomagkezelő);
# - torch helyett ONNX Runtime, q4f16 kvantált modellek (~120 MB az fp32 ~600 MB helyett);
# - csak a ténylegesen importált csomagok (numpy, onnxruntime, pillow, tokenizers),
#   az onnxruntime / tokenizers csak eszközökhöz kellő függőségei (sympy, protobuf,
#   huggingface-hub ...) nélkül; tesztek, fejlécek, eszközök törölve.
# A build-stage Pythonja (3.13) megegyezik a distroless image Debian 13-as Pythonjával.

ARG PY=3.13

# ---- modellfájlok (rögzített revízió + sha256 ellenőrzés) ----
FROM python:${PY}-slim-trixie AS models
ARG HF_REPO=Xenova/clip-vit-base-patch32
ARG HF_REV=6b7c523703ae26e39be4b03774966f8571c7f523
RUN <<EOF
python - <<PY
import hashlib, urllib.request, pathlib
base = "https://huggingface.co/${HF_REPO}/resolve/${HF_REV}/"
files = {
    "onnx/text_model_q4f16.onnx": "7640460b1389da7d4fa3b3ebcc80299fbe6850b209a009b5067d25c4a9d027d2",
    "onnx/vision_model_q4f16.onnx": "d238c4e0afe798c47c5991a046b923c5bcbeed19c2d75d7c0db845ba73bb7b87",
    "tokenizer.json": "f7f3b7af117d467b58374797691a6438d3e6b9e9cef800dfd5dced7f697a90cd",
}
out = pathlib.Path("/models"); out.mkdir()
for name, sha in files.items():
    data = urllib.request.urlopen(base + name, timeout=300).read()
    digest = hashlib.sha256(data).hexdigest()
    if digest != sha:
        raise SystemExit(f"{name}: sha256 mismatch {digest}")
    (out / pathlib.Path(name).name).write_bytes(data)
    print(name, len(data), digest)
PY
EOF

# ---- Python csomagok ----
FROM python:${PY}-slim-trixie AS deps
COPY --from=ghcr.io/astral-sh/uv:0.9 /uv /usr/local/bin/uv
RUN apt-get update && apt-get install -y --no-install-recommends binutils \
 && rm -rf /var/lib/apt/lists/*
WORKDIR /src
COPY pyproject.toml uv.lock ./
COPY src/database/pyproject.toml src/database/
COPY src/backend/pyproject.toml  src/backend/
COPY src/frontend/pyproject.toml src/frontend/
COPY src/clip/pyproject.toml     src/clip/
# a lockból csak a négy közvetlen függőség (hash-ekkel együtt), tranzitívak nélkül
RUN --mount=type=cache,target=/root/.cache/uv <<EOF
set -eu
uv export --frozen --no-dev --no-emit-workspace --package pixie-clip --no-header \
  --no-annotate -o /tmp/all.txt
awk '/^[a-z]/ { keep = ($0 ~ /^(numpy|onnxruntime|pillow|tokenizers)==/) } keep' \
  /tmp/all.txt > /tmp/req.txt
test "$(grep -c '^[a-z]' /tmp/req.txt)" -eq 4
cat /tmp/req.txt | grep '^[a-z]'
uv pip install --no-deps --require-hashes --target /opt/site --python /usr/local/bin/python3 \
  -r /tmp/req.txt
cd /opt/site
rm -rf numpy/*/tests numpy/tests numpy/f2py numpy/_pyinstaller numpy/_core/include \
  numpy/testing \
  onnxruntime/tools onnxruntime/transformers onnxruntime/quantization onnxruntime/datasets \
  onnxruntime/backend numpy/_core/_*_tests.*.so \
  PIL/*Tk* PIL/_imagingtk.*.so bin
# a Pillow-ből csak JPEG / PNG / WebP kell: AVIF, betűtípus (FreeType) és ICC (LCMS) nélkül
rm -f PIL/_avif.*.so PIL/_imagingft.*.so PIL/_imagingcms.*.so \
  pillow.libs/libavif-* pillow.libs/libfreetype-* pillow.libs/libharfbuzz-* \
  pillow.libs/libbrotli* pillow.libs/libpng16-* pillow.libs/liblcms2-*
find . -name '__pycache__' -prune -exec rm -rf {} +
find . -name '*.pyi' -delete
find . -name '*.so*' -type f -exec strip --strip-unneeded {} +
EOF

# ---- futtatókörnyezet ----
FROM gcr.io/distroless/python3-debian13:nonroot
# a :nonroot alap is ezzel fut; explicit, hogy a Dockerfile-ból is látszódjon (Trivy DS-0002)
USER 65532:65532
COPY --from=deps   /opt/site /opt/site
COPY --from=models /models   /models
COPY src/clip/src/pixie_clip /opt/site/pixie_clip
ENV PYTHONPATH=/opt/site CLIP_MODEL_DIR=/models PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
# a build megbukik, ha a modell nem tölthető be vagy rossz beágyazást ad
RUN ["python3", "-m", "pixie_clip", "--self-test"]
EXPOSE 8000
HEALTHCHECK --interval=10s --timeout=3s --start-period=20s --retries=3 \
  CMD ["python3", "-c", "import urllib.request,sys; sys.exit(urllib.request.urlopen('http://127.0.0.1:8000/healthz', timeout=2).status != 200)"]
ENTRYPOINT ["python3", "-m", "pixie_clip"]
