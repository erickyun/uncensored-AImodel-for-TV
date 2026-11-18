# training/

Fine-tuning tools for the TV Butler model. The full guide is in [docs/TRAINING.md](../docs/TRAINING.md).

- `make_dataset.py` builds the training JSONL (stdlib only): `python training/make_dataset.py --persona rude --lang both --out data/train.jsonl` (also: `--from-log butler.log`, `--csv my_examples.csv`; lines of `butler/script.json` are included by default, `--no-include-script` to skip)
- `train_lora.py` trains a LoRA and writes a merged fp16 model (needs an NVIDIA GPU or Colab): `pip install -r training/requirements.txt`
- `colab_train.ipynb` runs the whole path on a free Colab T4 GPU: dataset, train, GGUF, Q4_K_M, download (not run on Colab yet).
- `requirements.txt` the packages for training (not needed on the TV box).
