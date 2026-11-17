# training/

Fine-tuning tools for the TV Butler model. The full guide is in [docs/TRAINING.md](../docs/TRAINING.md).

- `make_dataset.py` builds the training JSONL (stdlib only): `python training/make_dataset.py --persona rude --lang both --out data/train.jsonl`
- `train_lora.py` trains a LoRA and writes a merged fp16 model (needs an NVIDIA GPU or Colab): `pip install -r training/requirements.txt`
- `requirements.txt` the packages for training (not needed on the TV box).
