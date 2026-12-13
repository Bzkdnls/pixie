"""CLIP ViT-B/32 szöveg- és képbeágyazás ONNX Runtime-mal (torch nélkül).

A modell a ``Xenova/clip-vit-base-patch32`` ONNX exportja, q4f16 kvantálással
(szöveg ~69 MB, kép ~50 MB). Az fp32 modellhez mért koszinusz-hasonlóság
szövegre ≥ 0,979, képre ≥ 0,963, a szöveg→kép rangsor azonos.

Az előfeldolgozás a Hugging Face ``CLIPImageProcessor`` lépéseit követi:
RGB → a rövidebb oldal 224 px (bicubic) → középső 224x224 kivágás → [0, 1] →
normalizálás a CLIP átlagával/szórásával. Minden kimenet L2-normalizált, így a
koszinusz-hasonlóság egyszerű skaláris szorzat.
"""

import io
import os
import threading
import warnings
from dataclasses import dataclass
from pathlib import Path
from typing import Final

import numpy as np
import onnxruntime as ort
from numpy.typing import NDArray
from PIL import Image, ImageOps, UnidentifiedImageError
from tokenizers import Tokenizer

DIM: Final = 512
SIZE: Final = 224
CONTEXT: Final = 77
MAX_TEXT_CHARS: Final = 1000
MAX_PIXELS: Final = 40_000_000
MEAN: Final = np.array([0.48145466, 0.4578275, 0.40821073], dtype=np.float32)
STD: Final = np.array([0.26862954, 0.26130258, 0.27577711], dtype=np.float32)

TEXT_MODEL: Final = "text_model_q4f16.onnx"
VISION_MODEL: Final = "vision_model_q4f16.onnx"
TOKENIZER: Final = "tokenizer.json"

Vector = NDArray[np.float32]


class InvalidInputError(ValueError):
    """A bemenet nem dolgozható fel (az üzenet a hívónak szól)."""


def _normalize(vec: NDArray[np.float32]) -> Vector:
    norm = float(np.linalg.norm(vec))
    if not np.isfinite(norm) or norm == 0.0:
        msg = "a modell érvénytelen beágyazást adott"
        raise RuntimeError(msg)
    return (vec / norm).astype(np.float32)


def _check_pixels(img: Image.Image) -> None:
    if img.width * img.height > MAX_PIXELS:
        msg = "a kép felbontása túl nagy"
        raise InvalidInputError(msg)


def load_image(data: bytes) -> Image.Image:
    """Kép dekódolása a pixelszám-korlát betartásával (decompression bomb ellen)."""
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("error", Image.DecompressionBombWarning)
            img = Image.open(io.BytesIO(data))
            _check_pixels(img)
            img.load()
    except InvalidInputError:
        raise
    except (
        UnidentifiedImageError,
        OSError,
        SyntaxError,
        ValueError,
        Image.DecompressionBombError,
        Image.DecompressionBombWarning,
    ):
        msg = "a fájl nem érvényes kép"
        raise InvalidInputError(msg) from None
    return img


def preprocess(image: Image.Image) -> NDArray[np.float32]:
    """PIL kép → (1, 3, 224, 224) float32 tenzor."""
    img = ImageOps.exif_transpose(image).convert("RGB")
    w, h = img.size
    if w < 1 or h < 1:
        msg = "üres kép"
        raise InvalidInputError(msg)
    # a rövidebb oldal 224 px, a hosszabb arányosan (a HF int()-tel csonkol)
    if w <= h:
        new_w, new_h = SIZE, max(SIZE, int(SIZE * h / w))
    else:
        new_w, new_h = max(SIZE, int(SIZE * w / h)), SIZE
    img = img.resize((new_w, new_h), Image.Resampling.BICUBIC)
    left, top = (new_w - SIZE) // 2, (new_h - SIZE) // 2
    img = img.crop((left, top, left + SIZE, top + SIZE))
    arr = np.asarray(img, dtype=np.float32) / np.float32(255.0)
    arr = (arr - MEAN) / STD
    return np.ascontiguousarray(arr.transpose(2, 0, 1)[np.newaxis], dtype=np.float32)


@dataclass(frozen=True)
class ModelInfo:
    name: str
    dim: int


class ClipModel:
    """Szálbiztos: az ``InferenceSession.run`` párhuzamosan hívható."""

    info: Final = ModelInfo("openai/clip-vit-base-patch32 (onnx q4f16)", DIM)

    def __init__(self, model_dir: Path, threads: int = 2) -> None:
        opts = ort.SessionOptions()
        opts.intra_op_num_threads = threads
        opts.inter_op_num_threads = 1
        opts.graph_optimization_level = ort.GraphOptimizationLevel.ORT_ENABLE_ALL
        providers = ["CPUExecutionProvider"]
        self._text = ort.InferenceSession(
            str(model_dir / TEXT_MODEL), sess_options=opts, providers=providers
        )
        self._vision = ort.InferenceSession(
            str(model_dir / VISION_MODEL), sess_options=opts, providers=providers
        )
        tok = Tokenizer.from_file(str(model_dir / TOKENIZER))
        # a <|startoftext|> és <|endoftext|> tokenek is beleférnek a 77-be
        tok.enable_truncation(CONTEXT)  # pyright: ignore[reportUnknownMemberType]
        tok.no_padding()
        self._tokenizer = tok
        self._tok_lock = threading.Lock()  # a Tokenizer konfigurációja megosztott állapot

    def embed_text(self, text: str) -> Vector:
        cleaned = text.strip()
        if not cleaned:
            msg = "a szöveg nem lehet üres"
            raise InvalidInputError(msg)
        if len(cleaned) > MAX_TEXT_CHARS:
            msg = f"a szöveg legfeljebb {MAX_TEXT_CHARS} karakter lehet"
            raise InvalidInputError(msg)
        with self._tok_lock:
            ids = self._tokenizer.encode(cleaned).ids
        # egyelemű batch, padding nélkül: a modell az EOS token (legnagyobb id) helyén pooloz
        feeds = {"input_ids": np.asarray([ids], dtype=np.int64)}
        out = self._text.run(["text_embeds"], feeds)[0]
        return _normalize(np.asarray(out, dtype=np.float32)[0])

    def embed_image(self, data: bytes) -> Vector:
        with load_image(data) as img:
            pixels = preprocess(img)
        out = self._vision.run(["image_embeds"], {"pixel_values": pixels})[0]
        return _normalize(np.asarray(out, dtype=np.float32)[0])


def model_dir_from_env() -> Path:
    return Path(os.environ.get("CLIP_MODEL_DIR", "/models"))


def threads_from_env() -> int:
    return max(1, int(os.environ.get("CLIP_THREADS", "2")))
