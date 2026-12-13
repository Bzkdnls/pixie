# ADR-0003: CLIP ONNX Runtime-mal, kvantált modellel, distroless image-ben

**Állapot:** elfogadva

## Kontextus
A szöveg → kép kereséshez a CLIP ViT-B/32 modellt használjuk. A szokásos PyTorch-alapú
futtatás image-e több GB, a host CPU-only, a modellnek gyorsan kell indulnia és kis
memóriában futnia.

## Döntés
- ONNX Runtime és `q4f16` kvantált modellfájlok (`Xenova/clip-vit-base-patch32`, rögzített
  revízió, sha256-ellenőrzéssel a buildben).
- Csak a négy közvetlenül használt csomag (numpy, onnxruntime, pillow, tokenizers) kerül
  az image-be, hash-ellenőrzéssel; a felesleges részeket (tesztek, eszközök) a build törli.
- Futtatókörnyezet: `gcr.io/distroless/python3-debian13:nonroot` (nincs shell, csomagkezelő).
- A build megbukik, ha a modell nem tölthető be, vagy a piros kép nem a "red" szöveghez áll
  közelebb (`--self-test`).

## Következmények
- Az image ~312 MB (a modellel együtt), a backend image-énél csak kicsit nagyobb.
- A kvantálás kis pontosságvesztéssel jár; a stack-teszt a valódi modellel ellenőrzi a
  rangsorolás helyességét (`test_clip_real_model_ranks_text_correctly`).
- A distroless image-ben nincs shell, ezért a tesztek és a healthcheck Pythonnal futnak.

## Elvetett alternatívák
- **PyTorch + transformers:** több GB-os image, lassú indulás, CPU-n sem gyorsabb.
- **Külső embedding API:** hálózati függőség, költség és adatkiadás a felhasználói képekről.
